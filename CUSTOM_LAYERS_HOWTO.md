# Custom Layers Quick Start Guide

This guide shows how to upload models with custom Keras layers to your federated learning system.

## Upload Model with Custom Layers

### Single Layer File
```bash
curl -X POST \
  -F "model=@my_model.keras" \
  -F "layers=@layers.py" \
  -F "researcher=your-name" \
  -F "target=incoming" \
  http://localhost:8000/models/upload-direct


#EXAMPLE:
curl -X POST \
  -F "model=@test_model.keras" \
  -F "layers=@layers.py" \
  -F "researcher=AR" \
  -F "target=incoming" \
  http://localhost:8000/models/upload-direct

#EXAMPLE WITH CUSTOM FILENAME:
curl -X POST \
  -F "model=@test_model.keras" \
  -F "layers=@layers.py" \
  -F "researcher=AR" \
  -F "target=incoming" \
  -F "model_filename=test_model.keras" \
  http://localhost:8000/models/upload-direct


#FUTURE WITH AUTH
curl -X POST \
  -H "Authorization: Bearer YOUR_API_TOKEN" \
  -F "model=@/path/to/your/model.keras" \
  -F "layers=@/path/to/layers.py" \
  -F "layers=@/path/to/additional_layers.py" \
  -F "researcher=researcher1" \
  -F "target=incoming" \
  http://your-api-url/models/upload
```



```




### Multiple Layer Files
```bash
curl -X POST \
  -F "model=@my_model.keras" \
  -F "layers=@layers.py" \
  -F "layers=@sample-layers.py" \
  -F "researcher=your-name" \
  -F "target=staging" \
  http://localhost:8000/models/upload-direct
```

## Start Federated Training

```bash
curl -X POST \
  -H "Content-Type: application/json" \
  -d '{"continue_training": "false"}' \
  http://localhost:8000/start
```

## Parameters

- **model**: Your `.keras` model file
- **layers**: Custom layer `.py` files (repeat for multiple files)
- **researcher**: Your name/identifier
- **target**: 
  - `"incoming"` for new training sessions
  - `"staging"` for continuing existing training
- **model_filename** (optional): Custom filename for the uploaded model
  - If not specified, defaults to:
    - `"incoming_init.keras"` for incoming directory
    - `"latest_trained_model.keras"` for staging directory
- **continue_training**: 
  - `"false"` loads from incoming directory
  - `"true"` loads from staging directory

## Troubleshooting

**Check upload job status:**
```bash
kubectl get jobs | grep direct-load
```

**Check PVC contents:**
```bash
kubectl exec -it observer-pod -- ls -la /app/models/incoming/
kubectl exec -it observer-pod -- ls -la /app/models/incoming/layers/
```

**File Renaming:**
By default, uploaded model files are renamed to:
- `incoming_init.keras` when uploaded to the incoming directory
- `latest_trained_model.keras` when uploaded to the staging directory

If you don't see your original filename in the PVC, check for these default filenames. To preserve your original filename, use the `model_filename` parameter as shown in the examples above.

**Check training status:**
```bash
curl http://localhost:8000/status
```

## How It Works

1. Upload creates `/app/models/{target}/model.keras` and `/app/models/{target}/layers/*.py`
2. Flower server/client automatically detect and load custom layers
3. Your custom layers (like `MyScalingLayer`) are available during training
4. No code changes needed in flower components
