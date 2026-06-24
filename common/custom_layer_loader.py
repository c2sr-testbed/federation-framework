import os
import sys
import importlib
import logging
import tensorflow as tf
from typing import Dict, Any

logger = logging.getLogger(__name__)


def get_keras_version_info():
    """Get detailed information about the Keras version being used."""
    try:
        tf_version = tf.__version__

        # Check if standalone Keras is available
        try:
            import keras
            keras_version = keras.__version__
            keras_source = "standalone"
        except ImportError:
            keras_version = tf.keras.__version__ if hasattr(tf.keras, '__version__') else "unknown"
            keras_source = "tf.keras"

        logger.info(f"TensorFlow version: {tf_version}")
        logger.info(f"Keras version: {keras_version} (source: {keras_source})")

        return {
            'tf_version': tf_version,
            'keras_version': keras_version,
            'keras_source': keras_source,
            'is_keras3': keras_version.startswith('3.') if keras_version != "unknown" else False
        }
    except Exception as e:
        logger.warning(f"Could not determine Keras version info: {e}")
        return {
            'tf_version': 'unknown',
            'keras_version': 'unknown',
            'keras_source': 'unknown',
            'is_keras3': False
        }


# Add compatibility for different Keras versions
def get_keras_load_model():
    """
    Get the appropriate load_model function based on the available Keras version.
    Prioritizes standalone Keras 3.x over tf.keras for better compatibility.

    Returns:
        The appropriate load_model function
    """
    # Try standalone Keras first (Keras 3.x)
    try:
        import keras
        return keras.models.load_model
    except (ImportError, AttributeError):
        # Fall back to TensorFlow Keras if standalone not available
        try:
            return tf.keras.models.load_model
        except (ImportError, AttributeError):
            # If all else fails, raise an error
            raise ImportError("Could not import load_model from either keras or tf.keras")


def load_custom_objects(model_directory: str) -> Dict[str, Any]:
    """
    Load custom objects from layers directory if it exists.

    Args:
        model_directory: Directory containing the model file

    Returns:
        Dictionary of custom objects that can be passed to tf.keras.models.load_model
    """
    layers_path = os.path.join(model_directory, "layers")
    custom_objects = {}

    if not os.path.exists(layers_path):
        logger.info(f"No layers directory found at {layers_path}")
        return custom_objects

    logger.info(f"Loading custom layers from {layers_path}")
    logger.info(f"Contents of layers directory: {os.listdir(layers_path)}")

    # Add layers directory to Python path temporarily
    original_path = sys.path.copy()
    sys.path.insert(0, layers_path)

    try:
        # Try multiple approaches to load custom layers
        custom_objects = _load_custom_objects_dynamic(layers_path)

        # If dynamic loading didn't find any objects, try direct import of common layer names
        if not custom_objects:
            logger.info("Dynamic loading found no custom objects, trying direct import approach")
            custom_objects = _load_custom_objects_direct(layers_path)

        # If still no custom objects, try loading from individual .py files
        if not custom_objects:
            logger.info("Direct import found no custom objects, trying individual file loading")
            custom_objects = _load_custom_objects_from_files(layers_path)
    except Exception as e:
        logger.error(f"Error loading custom layers: {e}")
    finally:
        # Restore original Python path
        sys.path = original_path

    if custom_objects:
        logger.info(f"Successfully loaded {len(custom_objects)} custom objects: {list(custom_objects.keys())}")
    else:
        logger.info("No custom objects found")

    return custom_objects


def _load_custom_objects_dynamic(layers_path: str) -> Dict[str, Any]:
    """
    Dynamically load custom objects by inspecting all modules in the layers directory.

    Args:
        layers_path: Path to the directory containing layer modules

    Returns:
        Dictionary of custom objects
    """
    custom_objects = {}

    # Import all .py files and extract custom layers
    for file in os.listdir(layers_path):
        if file.endswith('.py') and not file.startswith('__'):
            module_name = file[:-3]
            try:
                logger.info(f"Importing module: {module_name}")
                module = importlib.import_module(module_name)

                # Extract classes that inherit from tf.keras.layers.Layer
                for name in dir(module):
                    obj = getattr(module, name)
                    if (isinstance(obj, type) and
                            issubclass(obj, tf.keras.layers.Layer) and
                            obj != tf.keras.layers.Layer):
                        custom_objects[name] = obj
                        logger.info(f"Loaded custom layer: {name}")

            except Exception as e:
                logger.warning(f"Failed to import {module_name}: {e}")

    return custom_objects


def _load_custom_objects_direct(layers_path: str) -> Dict[str, Any]:
    """
    Directly try to import common custom layer names from modules in the layers directory.

    Args:
        layers_path: Path to the directory containing layer modules

    Returns:
        Dictionary of custom objects
    """
    custom_objects = {}
    common_layer_names = ["MyScalingLayer"]  # Add more common layer names as needed

    for file in os.listdir(layers_path):
        if file.endswith('.py') and not file.startswith('__'):
            module_name = file[:-3]
            try:
                module = importlib.import_module(module_name)

                # Try to import common layer names directly
                for layer_name in common_layer_names:
                    if hasattr(module, layer_name):
                        layer_class = getattr(module, layer_name)
                        custom_objects[layer_name] = layer_class
                        logger.info(f"Directly loaded custom layer: {layer_name}")
            except Exception as e:
                logger.warning(f"Failed to directly import from {module_name}: {e}")

    return custom_objects


def _load_custom_objects_from_files(layers_path: str) -> Dict[str, Any]:
    """
    Load custom objects by executing Python files directly and extracting layer classes.

    Args:
        layers_path: Path to the directory containing layer modules

    Returns:
        Dictionary of custom objects
    """
    custom_objects = {}

    for file in os.listdir(layers_path):
        if file.endswith('.py') and not file.startswith('__'):
            file_path = os.path.join(layers_path, file)
            try:
                logger.info(f"Attempting to load custom objects from file: {file}")

                # Read and execute the file content
                with open(file_path, 'r') as f:
                    file_content = f.read()

                # Create a namespace to execute the file
                namespace = {'__name__': '__main__'}

                # Add necessary imports to the namespace
                namespace.update({
                    'tensorflow': tf,
                    'tf': tf,
                    'register_keras_serializable': tf.keras.utils.register_keras_serializable
                })

                # Execute the file content
                exec(file_content, namespace)

                # Extract custom layer classes
                for name, obj in namespace.items():
                    if (isinstance(obj, type) and
                            hasattr(obj, '__bases__') and
                            any(issubclass(obj, tf.keras.layers.Layer) for base in obj.__bases__ if
                                hasattr(base, '__module__'))):
                        custom_objects[name] = obj
                        logger.info(f"Loaded custom layer from file execution: {name}")

            except Exception as e:
                logger.warning(f"Failed to load custom objects from file {file}: {e}")

    return custom_objects


def load_model_with_custom_objects(model_path: str) -> tf.keras.Model:
    """
    Load a Keras model with automatic custom object detection and version compatibility.

    Args:
        model_path: Path to the model file

    Returns:
        Loaded Keras model
    """
    # Get version information
    version_info = get_keras_version_info()

    model_directory = os.path.dirname(model_path)
    custom_objects = load_custom_objects(model_directory)

    # Add version-specific core layers to custom objects to handle deserialization issues
    core_layers = _get_version_specific_core_layers(version_info)

    for layer_name, layer_class in core_layers.items():
        if layer_name not in custom_objects:
            try:
                custom_objects[layer_name] = layer_class
                logger.info(f"Added {layer_name} to custom objects to handle deserialization")
            except AttributeError:
                logger.warning(f"Could not add {layer_name} to custom objects")

    # Get the appropriate load_model function
    load_model = get_keras_load_model()

    logger.info(f"Loading model from: {model_path}")
    logger.info(
        f"Keras version compatibility: TF {version_info['tf_version']}, Keras {version_info['keras_version']} ({version_info['keras_source']})")

    try:
        if custom_objects:
            logger.info(f"Using custom objects: {list(custom_objects.keys())}")
            model = load_model(model_path, custom_objects=custom_objects)
        else:
            logger.info("Loading model without custom objects")
            model = load_model(model_path)

        return model
    except Exception as e:
        logger.error(f"Error loading model: {e}")
        error_str = str(e)

        # Check if this is a Keras 3.x vs 2.x compatibility issue
        if version_info['is_keras3'] or "keras.src" in error_str:
            logger.info("Detected potential Keras 3.x compatibility issue, applying fixes")
            return _handle_keras3_compatibility_error(model_path, custom_objects, load_model, version_info)

        # Check if this is an InputLayer deserialization error
        if "InputLayer" in error_str and "TypeError" in error_str:
            logger.info("Detected InputLayer deserialization error, applying fix")
            return _handle_input_layer_error(model_path, custom_objects, load_model)

        # Check if this is the specific 'keras.src.models.functional' error
        if "keras.src.models.functional" in error_str and "cannot be imported" in error_str:
            logger.info("Detected 'keras.src.models.functional' import error, applying specific fix")
            return _handle_keras_src_import_error(model_path, custom_objects, load_model)

        # Try a fallback approach for older Keras versions
        try:
            logger.info("Attempting fallback loading method for older Keras versions")
            # For older Keras versions, try to load the model directly from the layers module
            layers_dir = os.path.join(model_directory, "layers")
            if os.path.exists(layers_dir):
                sys.path.insert(0, layers_dir)

                # Import all modules in the layers directory
                for file in os.listdir(layers_dir):
                    if file.endswith('.py') and not file.startswith('__'):
                        module_name = file[:-3]
                        try:
                            importlib.import_module(module_name)
                        except Exception as import_error:
                            logger.warning(f"Failed to import {module_name}: {import_error}")

            # Try loading again after importing modules
            model = load_model(model_path, custom_objects=custom_objects)
            return model
        except Exception as fallback_error:
            logger.error(f"Fallback loading method failed: {fallback_error}")
            raise


def _get_version_specific_core_layers(version_info: Dict[str, Any]) -> Dict[str, Any]:
    """Get core layers based on the Keras version being used."""
    core_layers = {
        'InputLayer': tf.keras.layers.InputLayer,
        'Dense': tf.keras.layers.Dense,
        'Layer': tf.keras.layers.Layer,
    }

    # Add additional layers for Keras 3.x compatibility
    if version_info['is_keras3']:
        try:
            # Try to add Keras 3.x specific layers if available
            core_layers.update({
                'Input': tf.keras.layers.Input,
                'Model': tf.keras.Model,
            })
        except AttributeError:
            logger.warning("Could not add Keras 3.x specific layers")

    return core_layers


def _handle_keras3_compatibility_error(model_path: str, custom_objects: Dict[str, Any], load_model,
                                       version_info: Dict[str, Any]) -> tf.keras.Model:
    """
    Handle Keras 3.x compatibility issues when loading models saved with different versions.
    
    Args:
        model_path: Path to the model file
        custom_objects: Dictionary of custom objects
        load_model: Function to load the model
        version_info: Version information dictionary
        
    Returns:
        Loaded Keras model
    """
    logger.info("Attempting to fix Keras 3.x compatibility issues")

    try:
        # Create compatibility modules for Keras 3.x imports
        import types

        # Common Keras 3.x modules that might be missing in Keras 2.x
        keras3_modules = [
            'keras.src.models.functional',
            'keras.src.layers.core',
            'keras.src.layers.input_layer',
            'keras.src.engine.base_layer',
            'keras.src.engine.input_layer',
        ]

        for module_path in keras3_modules:
            if module_path not in sys.modules:
                # Create parent modules
                parts = module_path.split('.')
                for i in range(1, len(parts)):
                    parent_path = '.'.join(parts[:i + 1])
                    if parent_path not in sys.modules:
                        sys.modules[parent_path] = types.ModuleType(parent_path)

                # Create the target module
                target_module = types.ModuleType(module_path)
                sys.modules[module_path] = target_module

                # Add common classes to the module
                if 'functional' in module_path:
                    target_module.Functional = tf.keras.Model
                elif 'input_layer' in module_path:
                    target_module.InputLayer = tf.keras.layers.InputLayer
                elif 'base_layer' in module_path:
                    target_module.Layer = tf.keras.layers.Layer
                elif 'core' in module_path:
                    target_module.Dense = tf.keras.layers.Dense

        # Enhanced custom objects with more compatibility mappings
        enhanced_custom_objects = {**custom_objects}

        # Add common Keras 3.x to 2.x mappings
        keras3_mappings = {
            'InputLayer': tf.keras.layers.InputLayer,
            'Dense': tf.keras.layers.Dense,
            'Layer': tf.keras.layers.Layer,
            'Input': tf.keras.layers.Input,
            'Model': tf.keras.Model,
            'Functional': tf.keras.Model,
        }

        enhanced_custom_objects.update(keras3_mappings)

        logger.info(f"Trying with Keras 3.x compatibility objects: {list(enhanced_custom_objects.keys())}")
        return load_model(model_path, custom_objects=enhanced_custom_objects)

    except Exception as e:
        logger.error(f"Keras 3.x compatibility fix failed: {e}")

        # Try the original InputLayer error handler as fallback
        return _handle_input_layer_error(model_path, custom_objects, load_model)


def _handle_input_layer_error(model_path: str, custom_objects: Dict[str, Any], load_model) -> tf.keras.Model:
    """
    Handle InputLayer deserialization errors by trying different approaches.

    Args:
        model_path: Path to the model file
        custom_objects: Dictionary of custom objects
        load_model: Function to load the model

    Returns:
        Loaded Keras model
    """
    logger.info("Attempting to fix InputLayer deserialization error")

    try:
        # Try adding more Keras layer types to custom objects
        additional_objects = {
            'InputLayer': tf.keras.layers.InputLayer,
            'Input': tf.keras.layers.Input,
            'Dense': tf.keras.layers.Dense,
            'Layer': tf.keras.layers.Layer,
        }

        # Merge with existing custom objects
        enhanced_custom_objects = {**custom_objects, **additional_objects}

        logger.info(f"Trying with enhanced custom objects: {list(enhanced_custom_objects.keys())}")
        return load_model(model_path, custom_objects=enhanced_custom_objects)

    except Exception as e:
        logger.error(f"Enhanced custom objects approach failed: {e}")

        # Try loading without any custom objects as a last resort
        try:
            logger.info("Attempting to load model without custom objects as fallback")
            return load_model(model_path)
        except Exception as fallback_e:
            logger.error(f"Fallback without custom objects failed: {fallback_e}")
            raise


def _handle_keras_src_import_error(model_path: str, custom_objects: Dict[str, Any], load_model) -> tf.keras.Model:
    """
    Handle the specific error related to 'keras.src.models.functional' import.

    Args:
        model_path: Path to the model file
        custom_objects: Dictionary of custom objects
        load_model: Function to load the model

    Returns:
        Loaded Keras model
    """
    logger.info("Attempting to fix 'keras.src.models.functional' import error")

    try:
        # Try to create a compatibility module for keras.src.models.functional
        import sys
        import types

        # Create a dummy module for keras.src.models.functional
        if 'keras.src.models.functional' not in sys.modules:
            # Create parent modules if they don't exist
            for module_path in ['keras', 'keras.src', 'keras.src.models']:
                if module_path not in sys.modules:
                    sys.modules[module_path] = types.ModuleType(module_path)

            # Create the functional module
            functional_module = types.ModuleType('keras.src.models.functional')
            sys.modules['keras.src.models.functional'] = functional_module

            # Try to import the real Functional class from tf.keras
            try:
                from tensorflow.keras.models import Model as Functional
                functional_module.Functional = Functional
                logger.info("Successfully created compatibility module for keras.src.models.functional")
            except ImportError:
                logger.warning("Could not import Model from tensorflow.keras.models, using a dummy class")

                # Create a dummy Functional class as a last resort
                class DummyFunctional:
                    pass

                functional_module.Functional = DummyFunctional

        # Try loading the model again
        return load_model(model_path, custom_objects=custom_objects)
    except Exception as e:
        logger.error(f"Failed to fix 'keras.src.models.functional' import error: {e}")
        raise
