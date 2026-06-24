import os
import logging
import tensorflow as tf

# Set up logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)


def download_mnist_dataset():
    """
    Download the MNIST dataset using TensorFlow and save it to the specified directory.
    This script is meant to be run as an initialization step before the main application.
    """
    print("Starting MNIST dataset download script...")
    logging.info("Starting MNIST dataset download script")

    try:
        # Define the data directory (same as in the main application)
        data_dir = os.getenv("MNIST_DATA_DIR", "/app/data/mnist_data")
        os.makedirs(data_dir, exist_ok=True)

        print(f"Downloading MNIST dataset to {data_dir}")
        logging.info(f"Downloading MNIST dataset to {data_dir}")

        # Download using TensorFlow (same as main script)
        mnist_path = os.path.join(data_dir, "mnist.npz")
        (x_train, y_train), (x_test, y_test) = tf.keras.datasets.mnist.load_data(path=mnist_path)

        print(f"Training dataset downloaded with {len(x_train)} samples")
        print(f"Test dataset downloaded with {len(x_test)} samples")
        logging.info(f"Training dataset: {len(x_train)} samples, Test dataset: {len(x_test)} samples")

        print("MNIST dataset download completed successfully")
        logging.info("MNIST dataset download completed successfully")

    except Exception as e:
        logging.error(f"Error downloading MNIST dataset: {str(e)}")
        print(f"ERROR: Failed to download MNIST dataset: {str(e)}")
        raise


if __name__ == "__main__":
    download_mnist_dataset()