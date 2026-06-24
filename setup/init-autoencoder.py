# setup/init_mnist_autoencoder_keras.py
import os
import tensorflow as tf

def check_mnist_data_exists(data_dir):
    """Check if MNIST data already exists in the specified directory"""
    mnist_file = os.path.join(data_dir, "mnist.npz")
    return os.path.exists(mnist_file)

# Get data directory
data_dir = os.getenv("MNIST_DATA_DIR", "/app/data/mnist_data")
os.makedirs(data_dir, exist_ok=True)

# Check if MNIST data already exists (pre-downloaded by init container)
if check_mnist_data_exists(data_dir):
    print(f"MNIST data already exists at {data_dir}, using existing data")
    # Load existing data
    (x_train, _), (x_test, _) = tf.keras.datasets.mnist.load_data(path=os.path.join(data_dir, "mnist.npz"))
else:
    print(f"MNIST data not found at {data_dir}, downloading...")
    # Download MNIST data if not available
    (x_train, _), (x_test, _) = tf.keras.datasets.mnist.load_data(path=os.path.join(data_dir, "mnist.npz"))

print(f"MNIST data loaded: {x_train.shape[0]} training samples, {x_test.shape[0]} test samples")

# Define a simple autoencoder
input_img = tf.keras.Input(shape=(28, 28), name="input")
x = tf.keras.layers.Flatten()(input_img)
x = tf.keras.layers.Dense(128, activation="relu")(x)
x = tf.keras.layers.Dense(32, activation="relu")(x)
x = tf.keras.layers.Dense(128, activation="relu")(x)
x = tf.keras.layers.Dense(28 * 28, activation="sigmoid")(x)
output_img = tf.keras.layers.Reshape((28, 28))(x)
autoencoder = tf.keras.Model(input_img, output_img, name="mnist_autoencoder")

# Save the model as .keras
model_path = os.getenv("MODEL_PATH", "/app/models/incoming/incoming_init.keras")
os.makedirs(os.path.dirname(model_path), exist_ok=True)
autoencoder.save(model_path)
print(f"Saved initial Keras autoencoder to {model_path}")
