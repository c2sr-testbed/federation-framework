import mlflow
from mlflow.tensorflow import load_model as load_tf_model


print("Setting tracking uri")
mlflow.set_tracking_uri("http://localhost:30008")
model_uri = "models:/my_anomaly_transformer/17"
print("getting model")
tf_model = mlflow.tensorflow.load_model(model_uri)
print("Loading keras model")
keras_model = load_tf_model(model_uri)

keras_model.summary()
print(keras_model)

weights_uri = "mlflow-artifacts:/619813703268026238/d4578aee2dad4c69ad9550f30b8aea34/artifacts/round_3/round_3_weights.weights.h5"
local_weights_path = mlflow.artifacts.download_artifacts(artifact_uri=weights_uri)

keras_model.load_weights(local_weights_path)

