import os
import logging
import boto3
import shutil
from datetime import datetime
import io, zipfile
from flask import Flask, request, jsonify, send_file, abort
import kubernetes
from kubernetes import client, config
import time
import copy

# Set up logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    handlers=[
        logging.StreamHandler()
    ]
)
logger = logging.getLogger(__name__)

app = Flask(__name__)

# Load kubernetes configuration
try:
    config.load_incluster_config()  # When running inside cluster
    logger.info("Loaded in-cluster Kubernetes configuration")
except:
    try:
        config.load_kube_config()  # For local testing
        logger.info("Loaded local Kubernetes configuration")
    except:
        logger.error("Failed to load Kubernetes configuration")
        raise

api = client.AppsV1Api()
core_api = client.CoreV1Api()

@app.route('/health', methods=['GET'])
def health_check():
    return jsonify({'status': 'healthy'})

# S3 helper functions
def download_from_s3(bucket_name, s3_key, local_path):
    """Download a file from S3 to a local path"""
    try:
        logger.info(f"Downloading from S3: s3://{bucket_name}/{s3_key} to {local_path}")
        s3_client = boto3.client('s3')
        s3_client.download_file(bucket_name, s3_key, local_path)
        logger.info(f"Download complete: {local_path}")
        return True
    except Exception as e:
        logger.error(f"Error downloading from S3: {e}")
        return False

def list_s3_models(bucket_name, prefix="models/"):
    """List available models in S3 bucket"""
    try:
        logger.info(f"Listing models in S3: s3://{bucket_name}/{prefix}")
        s3_client = boto3.client('s3')
        response = s3_client.list_objects_v2(Bucket=bucket_name, Prefix=prefix)

        models = []
        if 'Contents' in response:
            for obj in response['Contents']:
                key = obj['Key']
                if key.endswith('.keras'):
                    models.append({
                        'key': key,
                        'size': obj['Size'],
                        'last_modified': obj['LastModified'].strftime('%Y-%m-%d %H:%M:%S')
                    })

        return models
    except Exception as e:
        logger.error(f"Error listing S3 models: {e}")
        return []

@app.route('/models/upload-direct', methods=['POST'])
def upload_model_direct():
    """Upload a model file and optional custom layers directly to the PVC (no S3)"""
    try:
        # Check if the request has the model file part
        if 'model' not in request.files:
            return jsonify({'status': 'error', 'message': 'No model file in request'}), 400

        model_file = request.files['model']
        layer_files = request.files.getlist('layers')  # Get optional layer files
        researcher = request.form.get('researcher', 'unknown')
        target = request.form.get('target', 'incoming')
        model_filename = request.form.get('model_filename')
        timestamp = request.form.get('timestamp', datetime.now().strftime('%Y%m%d-%H%M%S'))

        # Validate target
        if target not in ['incoming', 'staging']:
            return jsonify({'status': 'error', 'message': 'Invalid target area'}), 400

        # Set default model filename based on target if not provided
        if not model_filename:
            model_filename = "incoming_init.keras" if target == "incoming" else "latest_trained_model.keras"

        # Save the uploaded files to a temporary location accessible by Kubernetes jobs
        temp_dir = '/tmp/uploads'
        os.makedirs(temp_dir, exist_ok=True)

        # Save model file
        temp_model_path = os.path.join(temp_dir, f"{timestamp}-{model_file.filename}")
        model_file.save(temp_model_path)
        logger.info(f"Saved uploaded model to {temp_model_path}")

        # Save layer files if provided
        temp_layer_paths = []
        layer_filenames = []
        if layer_files:
            for layer_file in layer_files:
                if layer_file.filename and layer_file.filename.endswith('.py'):
                    temp_layer_path = os.path.join(temp_dir, f"{timestamp}-{layer_file.filename}")
                    layer_file.save(temp_layer_path)
                    temp_layer_paths.append(temp_layer_path)
                    layer_filenames.append(layer_file.filename)
                    logger.info(f"Saved uploaded layer file to {temp_layer_path}")

        # Create a Kubernetes job to copy files directly to PVC
        job_name = f"direct-load-{target}-{timestamp}"

        # Build the command to copy model and layers to PVC
        copy_commands = [
            f"mkdir -p /app/models/{target}/layers",
            f"cp /tmp/uploads/{timestamp}-{model_file.filename} /app/models/{target}/{model_filename}"
        ]

        # Add commands to copy layer files
        for i, layer_filename in enumerate(layer_filenames):
            copy_commands.append(f"cp /tmp/uploads/{timestamp}-{layer_filename} /app/models/{target}/layers/{layer_filename}")

        copy_commands.append(f"echo 'Model and layers copied to {target}'")
        copy_commands.append("ls -la /app/models/" + target + "/")
        if layer_filenames:
            copy_commands.append("ls -la /app/models/" + target + "/layers/")

        full_command = " && ".join(copy_commands)

        job = client.V1Job(
            metadata=client.V1ObjectMeta(name=job_name),
            spec=client.V1JobSpec(
                template=client.V1PodTemplateSpec(
                    spec=client.V1PodSpec(
                        containers=[
                            client.V1Container(
                                name=f"direct-load-{target}",
                                image="busybox",
                                command=["sh", "-c", full_command],
                                volume_mounts=[
                                    client.V1VolumeMount(
                                        name="workspace-storage",
                                        mount_path="/app/models",
                                        sub_path="models"
                                    ),
                                    client.V1VolumeMount(
                                        name="temp-uploads",
                                        mount_path="/tmp/uploads"
                                    )
                                ]
                            )
                        ],
                        restart_policy="Never",
                        volumes=[
                            client.V1Volume(
                                name="workspace-storage",
                                persistent_volume_claim=client.V1PersistentVolumeClaimVolumeSource(
                                    claim_name="workspace-storage-pvc"
                                )
                            ),
                            client.V1Volume(
                                name="temp-uploads",
                                host_path=client.V1HostPathVolumeSource(
                                    path="/tmp/uploads",
                                    type="DirectoryOrCreate"
                                )
                            )
                        ]
                    )
                ),
                backoff_limit=1,
                ttl_seconds_after_finished=300  # Keep job around longer for debugging
            )
        )

        batch_api = client.BatchV1Api()
        batch_api.create_namespaced_job(namespace="default", body=job)

        # Clean up temp files after a delay (job needs time to access them)
        # Note: In production, you might want a cleanup job or different approach

        logger.info(f"Created job {job_name} to copy model and layers directly to {target}")
        return jsonify({
            'status': 'success',
            'message': f'Model and {len(layer_filenames)} layer files uploaded and being copied to {target} area',
            'job_name': job_name,
            'destination': f"{target}/{model_filename}",
            'layers_destination': f"{target}/layers/",
            'layer_files': layer_filenames,
            'temp_files': {
                'model': temp_model_path,
                'layers': temp_layer_paths
            }
        })

    except Exception as e:
        logger.error(f"Error uploading model and layers directly: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/models/upload', methods=['POST'])
def upload_model():
    """Upload a model file and optional custom layers directly to the API, which then handles S3 and PVC operations"""
    try:
        # Check if the request has the model file part
        if 'model' not in request.files:
            return jsonify({'status': 'error', 'message': 'No model file in request'}), 400

        model_file = request.files['model']
        layer_files = request.files.getlist('layers')  # Get optional layer files
        researcher = request.form.get('researcher', 'unknown')
        target = request.form.get('target', 'incoming')
        model_filename = request.form.get('model_filename')
        timestamp = request.form.get('timestamp', datetime.now().strftime('%Y%m%d-%H%M%S'))

        # Validate target
        if target not in ['incoming', 'staging']:
            return jsonify({'status': 'error', 'message': 'Invalid target area'}), 400

        # Set default model filename based on target if not provided
        if not model_filename:
            model_filename = "incoming_init.keras" if target == "incoming" else "latest_trained_model.keras"

        # Save the uploaded files temporarily
        temp_dir = '/tmp/model-uploads'
        os.makedirs(temp_dir, exist_ok=True)

        # Save model file
        temp_model_path = os.path.join(temp_dir, f"{timestamp}-{model_file.filename}")
        model_file.save(temp_model_path)
        logger.info(f"Saved uploaded model to {temp_model_path}")

        # Save layer files if provided
        temp_layer_paths = []
        layer_s3_keys = []
        if layer_files:
            for layer_file in layer_files:
                if layer_file.filename and layer_file.filename.endswith('.py'):
                    temp_layer_path = os.path.join(temp_dir, f"{timestamp}-{layer_file.filename}")
                    layer_file.save(temp_layer_path)
                    temp_layer_paths.append(temp_layer_path)
                    logger.info(f"Saved uploaded layer file to {temp_layer_path}")

        # Upload to S3
        s3_client = boto3.client('s3')
        bucket_name = os.environ.get('S3_BUCKET_NAME', 'default-bucket')

        # Upload model to S3
        model_s3_key = f"models/{researcher}/{timestamp}-{model_file.filename}"
        logger.info(f"Uploading model to S3: {bucket_name}/{model_s3_key}")
        s3_client.upload_file(temp_model_path, bucket_name, model_s3_key)

        # Upload layer files to S3
        for temp_layer_path in temp_layer_paths:
            layer_filename = os.path.basename(temp_layer_path).replace(f"{timestamp}-", "")
            layer_s3_key = f"models/{researcher}/layers/{timestamp}-{layer_filename}"
            logger.info(f"Uploading layer to S3: {bucket_name}/{layer_s3_key}")
            s3_client.upload_file(temp_layer_path, bucket_name, layer_s3_key)
            layer_s3_keys.append(layer_s3_key)

        # Clean up temp files
        os.remove(temp_model_path)
        for temp_layer_path in temp_layer_paths:
            os.remove(temp_layer_path)

        # Create a pod to download the model and layers from S3 to the target area
        job_name = f"load-{target}-{timestamp}"

        # Build the command to download model and layers
        download_commands = [
            f"mkdir -p /app/models/{target}/layers",
            f"aws s3 cp s3://{bucket_name}/{model_s3_key} /app/models/{target}/{model_filename}"
        ]

        # Add commands to download layer files
        for layer_s3_key in layer_s3_keys:
            layer_filename = os.path.basename(layer_s3_key).replace(f"{timestamp}-", "")
            download_commands.append(f"aws s3 cp s3://{bucket_name}/{layer_s3_key} /app/models/{target}/layers/{layer_filename}")

        download_commands.append(f"echo 'Model and layers loaded to {target}'")
        full_command = " && ".join(download_commands)

        job = client.V1Job(
            metadata=client.V1ObjectMeta(name=job_name),
            spec=client.V1JobSpec(
                template=client.V1PodTemplateSpec(
                    spec=client.V1PodSpec(
                        containers=[
                            client.V1Container(
                                name=f"load-{target}",
                                image="amazon/aws-cli",
                                command=["sh", "-c", full_command],
                                volume_mounts=[
                                    client.V1VolumeMount(
                                        name="workspace-storage",
                                        mount_path=f"/app/models/{target}",
                                        sub_path=f"models/{target}"
                                    )
                                ],
                                env=[
                                    client.V1EnvVar(name="AWS_ACCESS_KEY_ID", value=os.environ.get("AWS_ACCESS_KEY_ID", "")),
                                    client.V1EnvVar(name="AWS_SECRET_ACCESS_KEY", value=os.environ.get("AWS_SECRET_ACCESS_KEY", "")),
                                    client.V1EnvVar(name="AWS_DEFAULT_REGION", value=os.environ.get("AWS_DEFAULT_REGION", "us-east-1"))
                                ]
                            )
                        ],
                        restart_policy="Never",
                        volumes=[
                            client.V1Volume(
                                name="workspace-storage",
                                persistent_volume_claim=client.V1PersistentVolumeClaimVolumeSource(
                                    claim_name="workspace-storage-pvc"
                                )
                            )
                        ]
                    )
                ),
                backoff_limit=1,
                ttl_seconds_after_finished=60
            )
        )

        batch_api = client.BatchV1Api()
        batch_api.create_namespaced_job(namespace="default", body=job)

        logger.info(f"Created job {job_name} to load model and layers from S3 to {target}")
        return jsonify({
            'status': 'success',
            'message': f'Model and {len(layer_s3_keys)} layer files uploaded and being loaded to {target} area',
            'job_name': job_name,
            's3_bucket': bucket_name,
            'model_s3_key': model_s3_key,
            'layer_s3_keys': layer_s3_keys,
            'destination': f"{target}/{model_filename}",
            'layers_destination': f"{target}/layers/"
        })

    except Exception as e:
        logger.error(f"Error uploading model and layers: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/models/s3', methods=['GET'])
def get_s3_models():
    """List available models in S3"""
    bucket_name = request.args.get('bucket', os.environ.get('S3_BUCKET_NAME', 'default-bucket'))
    prefix = request.args.get('prefix', 'models/')

    models = list_s3_models(bucket_name, prefix)
    return jsonify({
        'bucket': bucket_name,
        'prefix': prefix,
        'models': models
    })

@app.route('/models/staging/clear', methods=['POST'])
def clear_staging_area():
    """Clear all models from the staging area"""
    try:
        # Create a pod to clear the staging area
        job_name = f"clear-staging-{datetime.now().strftime('%Y%m%d-%H%M%S')}"

        job = client.V1Job(
            metadata=client.V1ObjectMeta(name=job_name),
            spec=client.V1JobSpec(
                template=client.V1PodTemplateSpec(
                    spec=client.V1PodSpec(
                        containers=[
                            client.V1Container(
                                name="clear-staging",
                                image="busybox",
                                command=["sh", "-c", "rm -rf /app/models/staging/* && echo 'Staging area cleared'"],
                                volume_mounts=[
                                    client.V1VolumeMount(
                                        name="workspace-storage",
                                        mount_path="/app/models/staging",
                                        sub_path="models/staging"
                                    )
                                ]
                            )
                        ],
                        restart_policy="Never",
                        volumes=[
                            client.V1Volume(
                                name="workspace-storage",
                                persistent_volume_claim=client.V1PersistentVolumeClaimVolumeSource(
                                    claim_name="workspace-storage-pvc"
                                )
                            )
                        ]
                    )
                ),
                backoff_limit=1,
                ttl_seconds_after_finished=60
            )
        )

        batch_api = client.BatchV1Api()
        batch_api.create_namespaced_job(namespace="default", body=job)

        logger.info(f"Created job {job_name} to clear staging area")
        return jsonify({
            'status': 'success',
            'message': 'Staging area clear job started',
            'job_name': job_name
        })
    except Exception as e:
        logger.error(f"Error clearing staging area: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/models/incoming/clear', methods=['POST'])
def clear_incoming_area():
    """Clear all models from the incoming area"""
    try:
        # Create a pod to clear the incoming area
        job_name = f"clear-incoming-{datetime.now().strftime('%Y%m%d-%H%M%S')}"

        job = client.V1Job(
            metadata=client.V1ObjectMeta(name=job_name),
            spec=client.V1JobSpec(
                template=client.V1PodTemplateSpec(
                    spec=client.V1PodSpec(
                        containers=[
                            client.V1Container(
                                name="clear-incoming",
                                image="busybox",
                                command=["sh", "-c", "rm -rf /app/models/incoming/* && echo 'Incoming area cleared'"],
                                volume_mounts=[
                                    client.V1VolumeMount(
                                        name="workspace-storage",
                                        mount_path="/app/models/incoming",
                                        sub_path="models/incoming"
                                    )
                                ]
                            )
                        ],
                        restart_policy="Never",
                        volumes=[
                            client.V1Volume(
                                name="workspace-storage",
                                persistent_volume_claim=client.V1PersistentVolumeClaimVolumeSource(
                                    claim_name="workspace-storage-pvc"
                                )
                            )
                        ]
                    )
                ),
                backoff_limit=1,
                ttl_seconds_after_finished=60
            )
        )

        batch_api = client.BatchV1Api()
        batch_api.create_namespaced_job(namespace="default", body=job)

        logger.info(f"Created job {job_name} to clear incoming area")
        return jsonify({
            'status': 'success',
            'message': 'Incoming area clear job started',
            'job_name': job_name
        })
    except Exception as e:
        logger.error(f"Error clearing incoming area: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/models/staging/load', methods=['POST'])
def load_model_to_staging():
    """Load a model from S3 to the staging area"""
    try:
        data = request.json or {}
        bucket_name = data.get('bucket', os.environ.get('S3_BUCKET_NAME', 'default-bucket'))
        s3_key = data.get('s3_key')
        model_filename = data.get('model_filename', 'latest_trained_model.keras')

        if not s3_key:
            return jsonify({'status': 'error', 'message': 'Missing s3_key parameter'}), 400

        # Create a pod to download the model from S3 to staging
        job_name = f"load-staging-{datetime.now().strftime('%Y%m%d-%H%M%S')}"

        job = client.V1Job(
            metadata=client.V1ObjectMeta(name=job_name),
            spec=client.V1JobSpec(
                template=client.V1PodTemplateSpec(
                    spec=client.V1PodSpec(
                        containers=[
                            client.V1Container(
                                name="load-staging",
                                image="amazon/aws-cli",
                                command=["sh", "-c", f"aws s3 cp s3://{bucket_name}/{s3_key} /app/models/staging/{model_filename} && echo 'Model loaded to staging'"],
                                volume_mounts=[
                                    client.V1VolumeMount(
                                        name="workspace-storage",
                                        mount_path="/app/models/staging",
                                        sub_path="models/staging"
                                    )
                                ],
                                env=[
                                    client.V1EnvVar(name="AWS_ACCESS_KEY_ID", value=os.environ.get("AWS_ACCESS_KEY_ID", "")),
                                    client.V1EnvVar(name="AWS_SECRET_ACCESS_KEY", value=os.environ.get("AWS_SECRET_ACCESS_KEY", "")),
                                    client.V1EnvVar(name="AWS_DEFAULT_REGION", value=os.environ.get("AWS_DEFAULT_REGION", "us-east-1"))
                                ]
                            )
                        ],
                        restart_policy="Never",
                        volumes=[
                            client.V1Volume(
                                name="workspace-storage",
                                persistent_volume_claim=client.V1PersistentVolumeClaimVolumeSource(
                                    claim_name="workspace-storage-pvc"
                                )
                            )
                        ]
                    )
                ),
                backoff_limit=1,
                ttl_seconds_after_finished=60
            )
        )

        batch_api = client.BatchV1Api()
        batch_api.create_namespaced_job(namespace="default", body=job)

        logger.info(f"Created job {job_name} to load model from S3 to staging")
        return jsonify({
            'status': 'success',
            'message': 'Model load to staging job started',
            'job_name': job_name,
            'source': f"s3://{bucket_name}/{s3_key}",
            'destination': f"staging/{model_filename}"
        })
    except Exception as e:
        logger.error(f"Error loading model to staging: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/models/incoming/load', methods=['POST'])
def load_model_to_incoming():
    """Load a model from S3 to the incoming area"""
    try:
        data = request.json or {}
        bucket_name = data.get('bucket', os.environ.get('S3_BUCKET_NAME', 'default-bucket'))
        s3_key = data.get('s3_key')
        model_filename = data.get('model_filename', 'incoming_init.keras')

        if not s3_key:
            return jsonify({'status': 'error', 'message': 'Missing s3_key parameter'}), 400

        # Create a pod to download the model from S3 to incoming
        job_name = f"load-incoming-{datetime.now().strftime('%Y%m%d-%H%M%S')}"

        job = client.V1Job(
            metadata=client.V1ObjectMeta(name=job_name),
            spec=client.V1JobSpec(
                template=client.V1PodTemplateSpec(
                    spec=client.V1PodSpec(
                        containers=[
                            client.V1Container(
                                name="load-incoming",
                                image="amazon/aws-cli",
                                command=["sh", "-c", f"aws s3 cp s3://{bucket_name}/{s3_key} /app/models/incoming/{model_filename} && echo 'Model loaded to incoming'"],
                                volume_mounts=[
                                    client.V1VolumeMount(
                                        name="workspace-storage",
                                        mount_path="/app/models/incoming",
                                        sub_path="models/incoming"
                                    )
                                ],
                                env=[
                                    client.V1EnvVar(name="AWS_ACCESS_KEY_ID", value=os.environ.get("AWS_ACCESS_KEY_ID", "")),
                                    client.V1EnvVar(name="AWS_SECRET_ACCESS_KEY", value=os.environ.get("AWS_SECRET_ACCESS_KEY", "")),
                                    client.V1EnvVar(name="AWS_DEFAULT_REGION", value=os.environ.get("AWS_DEFAULT_REGION", "us-east-1"))
                                ]
                            )
                        ],
                        restart_policy="Never",
                        volumes=[
                            client.V1Volume(
                                name="workspace-storage",
                                persistent_volume_claim=client.V1PersistentVolumeClaimVolumeSource(
                                    claim_name="workspace-storage-pvc"
                                )
                            )
                        ]
                    )
                ),
                backoff_limit=1,
                ttl_seconds_after_finished=60
            )
        )

        batch_api = client.BatchV1Api()
        batch_api.create_namespaced_job(namespace="default", body=job)

        logger.info(f"Created job {job_name} to load model from S3 to incoming")
        return jsonify({
            'status': 'success',
            'message': 'Model load to incoming job started',
            'job_name': job_name,
            'source': f"s3://{bucket_name}/{s3_key}",
            'destination': f"incoming/{model_filename}"
        })
    except Exception as e:
        logger.error(f"Error loading model to incoming: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/start', methods=['POST'])
def start_training():
    data = request.json or {}
    continue_training = data.get('continue_training', 'true')
    staging_model = data.get('staging_model_filename', 'latest_trained_model.keras')
    session_id = data.get('session_id', datetime.now().strftime('%Y%m%d-%H%M%S'))

    logger.info(f"Starting training session {session_id} with continue_training={continue_training}")

    # Create or update ConfigMap
    try:
        core_api.delete_namespaced_config_map(
            name='fl-session-config', 
            namespace='default'
        )
        logger.info("Deleted existing ConfigMap")
    except kubernetes.client.exceptions.ApiException as e:
        if e.status != 404:  # Ignore 404 Not Found
            logger.error(f"Error deleting ConfigMap: {e}")
            return jsonify({'status': 'error', 'message': str(e)}), 500

    config_map = client.V1ConfigMap(
        metadata=client.V1ObjectMeta(name='fl-session-config'),
        data={
            'session_id': session_id,
            'continue_training': continue_training,
            'staging_model_filename': staging_model
        }
    )

    try:
        core_api.create_namespaced_config_map(
            namespace='default', 
            body=config_map
        )
        logger.info("Created new ConfigMap")
    except Exception as e:
        logger.error(f"Error creating ConfigMap: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

    # Create server job from CronJob
    try:
        batch_api = client.BatchV1Api()

        # Get the CronJob
        server_cronjob = batch_api.read_namespaced_cron_job(
            name='flower-server',
            namespace='default'
        )

        # Create a Job from the CronJob template
        server_job_name = f"flower-server-{session_id}"
        server_job = client.V1Job(
            metadata=client.V1ObjectMeta(
                name=server_job_name,
                labels={"app": "flower-server", "session": session_id}
            ),
            spec=server_cronjob.spec.job_template.spec
        )

        # Create the Job
        batch_api.create_namespaced_job(
            namespace='default',
            body=server_job
        )
        logger.info(f"Created server job: {server_job_name}")
    except Exception as e:
        logger.error(f"Error creating server job: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

    # Wait for server to be ready before starting clients
    def is_server_ready(job_name, namespace='default'):
        """Check if the server pod is running and ready."""
        try:
            # Get the pods associated with the server job
            pods = core_api.list_namespaced_pod(
                namespace=namespace,
                label_selector=f"job-name={job_name}"
            )

            if not pods.items:
                logger.info(f"No pods found for job {job_name} yet, waiting...")
                return False

            # Check if at least one pod is running
            for pod in pods.items:
                if pod.status.phase == 'Running':
                    # Check if all containers in the pod are ready
                    if all(container_status.ready for container_status in pod.status.container_statuses):
                        logger.info(f"Server pod {pod.metadata.name} is running and ready")
                        return True

            logger.info(f"Server pods exist but not ready yet: {[pod.metadata.name for pod in pods.items]}")
            return False
        except Exception as e:
            logger.warning(f"Error checking server readiness: {e}")
            return False


    # Get retry configuration from environment variables
    max_retries = int(os.environ.get("SERVER_READINESS_MAX_RETRIES", "80"))
    retry_interval = int(os.environ.get("SERVER_READINESS_RETRY_INTERVAL", "2"))

    logger.info(f"Waiting for server job {server_job_name} to be ready...")
    retries = 0
    while retries < max_retries:
        if is_server_ready(server_job_name):
            logger.info("Server is ready to accept connections")
            break
        retries += 1
        time.sleep(retry_interval)

    if retries >= max_retries:
        logger.warning(f"Server may not be fully ready after {max_retries * retry_interval} seconds, but proceeding with client creation anyway")

    # Create client jobs from CronJob
    try:
        batch_api = client.BatchV1Api()
    
        # Get the CronJob
        client_cronjob = batch_api.read_namespaced_cron_job(
            name='flower-client',
            namespace='default'
        )
    
        ################### Making it dynamic
        agx_nodes = core_api.list_node(label_selector="group=agx").items
        client_jobs = []
    
        for i, n in enumerate(agx_nodes):
            node_name = n.metadata.name
            client_job_name = f"flower-client-{i}-{session_id}-{node_name[:20].lower()}"
    
            # copy the template so each job gets its own spec
            jspec = copy.deepcopy(client_cronjob.spec.job_template.spec)
    
            # make it run-to-completion and pin to this node
            jspec.template.spec.restart_policy = "Never"
            jspec.template.spec.node_name = node_name   # <- pin to node
            jspec.backoff_limit = 0                     # one-shot; no retries
            # jspec.ttl_seconds_after_finished = 300    # optional auto-clean
    
            client_job = client.V1Job(
                metadata=client.V1ObjectMeta(
                    name=client_job_name,
                    labels={"app": "flower-client", "session": session_id, "node": node_name}
                ),
                spec=jspec
            )
    
            batch_api.create_namespaced_job(namespace='default', body=client_job)
            client_jobs.append(client_job_name)
    
        logger.info(f"Created {len(client_jobs)} client jobs (one per AGX node)")
    except Exception as e:
        logger.error(f"Error creating client jobs: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500
    return jsonify({
        'status': 'started',
        'session_id': session_id,
        'continue_training': continue_training,
        'staging_model_filename': staging_model,
        'server_job': server_job_name,
        'client_jobs': client_jobs
    })

@app.route('/stop', methods=['POST'])
def stop_training():
    logger.info("Stopping training")

    # Get the current session ID
    try:
        config_map = core_api.read_namespaced_config_map(
            name='fl-session-config',
            namespace='default'
        )
        session_id = config_map.data.get('session_id', 'unknown')
    except:
        session_id = 'unknown'

    # Delete server job
    try:
        batch_api = client.BatchV1Api()

        # List all jobs with the flower-server label
        jobs = batch_api.list_namespaced_job(
            namespace='default',
            label_selector=f"app=flower-server"
        )

        # Delete each job
        for job in jobs.items:
            batch_api.delete_namespaced_job(
                name=job.metadata.name,
                namespace='default',
                body=client.V1DeleteOptions(
                    propagation_policy='Background'
                )
            )
            logger.info(f"Deleted server job: {job.metadata.name}")
    except Exception as e:
        logger.error(f"Error deleting server jobs: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

    # Delete client jobs
    try:
        batch_api = client.BatchV1Api()

        # List all jobs with the flower-client label
        jobs = batch_api.list_namespaced_job(
            namespace='default',
            label_selector=f"app=flower-client"
        )

        # Delete each job
        for job in jobs.items:
            batch_api.delete_namespaced_job(
                name=job.metadata.name,
                namespace='default',
                body=client.V1DeleteOptions(
                    propagation_policy='Background'
                )
            )
            logger.info(f"Deleted client job: {job.metadata.name}")
    except Exception as e:
        logger.error(f"Error deleting client jobs: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

    return jsonify({'status': 'stopped', 'session_id': session_id})

@app.route('/restart', methods=['POST'])
def restart_training():
    """Stop any existing training and start a new session"""
    logger.info("Restarting training")

    # Get current parameters from request or existing config
    data = request.json or {}

    try:
        # Try to get existing config for defaults
        try:
            config_map = core_api.read_namespaced_config_map(
                name='fl-session-config',
                namespace='default'
            )
            current_continue_training = config_map.data.get('continue_training', 'true')
            current_staging_model = config_map.data.get('staging_model_filename', 'latest_trained_model.keras')
        except:
            current_continue_training = 'true'
            current_staging_model = 'latest_trained_model.keras'

        # Use provided parameters or fall back to current values
        continue_training = data.get('continue_training', current_continue_training)
        staging_model = data.get('staging_model_filename', current_staging_model)
        session_id = datetime.now().strftime('%Y%m%d-%H%M%S')

        # First stop any existing training
        stop_result = stop_training()
        if isinstance(stop_result, tuple) and stop_result[1] >= 400:
            return stop_result

        # Then start new training with updated parameters
        new_data = {
            'continue_training': continue_training,
            'staging_model_filename': staging_model,
            'session_id': session_id
        }

        # Call start_training with the new data
        with app.test_request_context(json=new_data):
            return start_training()

    except Exception as e:
        logger.error(f"Error restarting training: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500

@app.route('/reset', methods=['POST'])
def reset_system():
    """Delete server and client CronJobs and Jobs completely for a fresh start"""
    logger.info("Resetting system - deleting CronJobs, Jobs, and ConfigMap")

    data = request.json or {}
    clear_staging = data.get('clear_staging', False)

    batch_api = client.BatchV1Api()

    # Delete all server jobs
    try:
        # List all jobs with the flower-server label
        jobs = batch_api.list_namespaced_job(
            namespace='default',
            label_selector=f"app=flower-server"
        )

        # Delete each job
        for job in jobs.items:
            batch_api.delete_namespaced_job(
                name=job.metadata.name,
                namespace='default',
                body=client.V1DeleteOptions(
                    propagation_policy='Background'
                )
            )
            logger.info(f"Deleted server job: {job.metadata.name}")
    except kubernetes.client.exceptions.ApiException as e:
        if e.status != 404:  # Ignore 404 Not Found
            logger.error(f"Error deleting server jobs: {e}")
            return jsonify({'status': 'error', 'message': str(e)}), 500

    # Delete all client jobs
    try:
        # List all jobs with the flower-client label
        jobs = batch_api.list_namespaced_job(
            namespace='default',
            label_selector=f"app=flower-client"
        )

        # Delete each job
        for job in jobs.items:
            batch_api.delete_namespaced_job(
                name=job.metadata.name,
                namespace='default',
                body=client.V1DeleteOptions(
                    propagation_policy='Background'
                )
            )
            logger.info(f"Deleted client job: {job.metadata.name}")
    except kubernetes.client.exceptions.ApiException as e:
        if e.status != 404:  # Ignore 404 Not Found
            logger.error(f"Error deleting client jobs: {e}")
            return jsonify({'status': 'error', 'message': str(e)}), 500

    # Delete server CronJob
    try:
        batch_api.delete_namespaced_cron_job(
            name='flower-server',
            namespace='default'
        )
        logger.info("Deleted server CronJob")
    except kubernetes.client.exceptions.ApiException as e:
        if e.status != 404:  # Ignore 404 Not Found
            logger.error(f"Error deleting server CronJob: {e}")
            return jsonify({'status': 'error', 'message': str(e)}), 500

    # Delete client CronJob
    try:
        batch_api.delete_namespaced_cron_job(
            name='flower-client',
            namespace='default'
        )
        logger.info("Deleted client CronJob")
    except kubernetes.client.exceptions.ApiException as e:
        if e.status != 404:  # Ignore 404 Not Found
            logger.error(f"Error deleting client CronJob: {e}")
            return jsonify({'status': 'error', 'message': str(e)}), 500

    # Delete ConfigMap
    try:
        core_api.delete_namespaced_config_map(
            name='fl-session-config', 
            namespace='default'
        )
        logger.info("Deleted ConfigMap")
    except kubernetes.client.exceptions.ApiException as e:
        if e.status != 404:  # Ignore 404 Not Found
            logger.error(f"Error deleting ConfigMap: {e}")

    # Optionally clear staging area
    staging_cleared = False
    if clear_staging:
        try:
            clear_result = clear_staging_area()
            logger.info("Cleared staging area")
            staging_cleared = True
        except Exception as e:
            logger.error(f"Error clearing staging area: {e}")

    return jsonify({
        'status': 'success',
        'message': 'System reset complete. Server and client CronJobs and Jobs deleted.',
        'staging_cleared': staging_cleared,
        'next_steps': 'Use deploy-flower-server.sh and deploy-flower-client.sh to redeploy.'
    })

@app.route('/status', methods=['GET'])
def get_status():
    try:
        batch_api = client.BatchV1Api()

        # Get server job statuses
        server_jobs = []
        try:
            # List all jobs with the flower-server label
            jobs = batch_api.list_namespaced_job(
                namespace='default',
                label_selector=f"app=flower-server"
            )

            for job in jobs.items:
                job_status = {
                    'name': job.metadata.name,
                    'active': job.status.active or 0,
                    'succeeded': job.status.succeeded or 0,
                    'failed': job.status.failed or 0,
                    'completion_time': job.status.completion_time.strftime('%Y-%m-%d %H:%M:%S') if job.status.completion_time else None,
                    'start_time': job.status.start_time.strftime('%Y-%m-%d %H:%M:%S') if job.status.start_time else None
                }
                server_jobs.append(job_status)
        except Exception as e:
            logger.error(f"Error getting server job status: {e}")
            server_jobs = []

        # Get client job statuses
        client_jobs = []
        try:
            # List all jobs with the flower-client label
            jobs = batch_api.list_namespaced_job(
                namespace='default',
                label_selector=f"app=flower-client"
            )

            for job in jobs.items:
                job_status = {
                    'name': job.metadata.name,
                    'active': job.status.active or 0,
                    'succeeded': job.status.succeeded or 0,
                    'failed': job.status.failed or 0,
                    'completion_time': job.status.completion_time.strftime('%Y-%m-%d %H:%M:%S') if job.status.completion_time else None,
                    'start_time': job.status.start_time.strftime('%Y-%m-%d %H:%M:%S') if job.status.start_time else None
                }
                client_jobs.append(job_status)
        except Exception as e:
            logger.error(f"Error getting client job status: {e}")
            client_jobs = []

        # Get ConfigMap for session info
        try:
            config_map = core_api.read_namespaced_config_map(
                name='fl-session-config',
                namespace='default'
            )
            session_id = config_map.data.get('session_id', 'unknown')
            continue_training = config_map.data.get('continue_training', 'unknown')
            staging_model = config_map.data.get('staging_model_filename', 'unknown')
        except:
            session_id = 'unknown'
            continue_training = 'unknown'
            staging_model = 'unknown'

        # Calculate active status
        server_active = sum(job.get('active', 0) for job in server_jobs) > 0
        client_active = sum(job.get('active', 0) for job in client_jobs) > 0

        return jsonify({
            'server_jobs': server_jobs,
            'client_jobs': client_jobs,
            'server_job_count': len(server_jobs),
            'client_job_count': len(client_jobs),
            'session_id': session_id,
            'continue_training': continue_training,
            'staging_model_filename': staging_model,
            'active': server_active or client_active
        })
    except Exception as e:
        logger.error(f"Error getting status: {e}")
        return jsonify({'status': 'error', 'message': str(e)}), 500


# TODO: Take LV Approval
# File Serve added to server model files to Clients from params passed from the Fed client

@app.route('/model', methods=['GET'])
def model_archive():
    # TODO: VL approval
    # Default to staging
    # Find it
    area = request.args.get('area', 'staging')
    if area not in ('incoming', 'staging', 'current'):
        return jsonify({'status':'error','message':'Invalid area'}), 400

    # zip it
    base_dir = os.path.join('/app/models/models', area)
    mem_file = io.BytesIO()
    with zipfile.ZipFile(mem_file, 'w', zipfile.ZIP_DEFLATED) as zf:
        for root, _, files in os.walk(base_dir):
            for fname in files:
                full_path = os.path.join(root, fname)
                arcname = os.path.relpath(full_path, base_dir)
                zf.write(full_path, arcname)
    mem_file.seek(0)

    # Send it
    return send_file(
        mem_file,
        mimetype='application/zip',
        download_name=f'{area}-model.zip',
        as_attachment=True
    )
if __name__ == '__main__':
    port = int(os.environ.get('PORT', 8000))
    app.run(host='0.0.0.0', port=port)
