.PHONY: build-flower-components build-training-api upload-model start-federation deploy-services clear-flower

build-flower-components:
	cd scripts && ./build-flower-components.sh

build-training-api:
	cd scripts && ./build-training-api.sh

upload-model:
	curl -X POST \
		-F "model=@./models/transformer_autoencoder/untrained_anomaly_transformer.keras" \
		-F "layers=@./models/transformer_autoencoder/layers.py" \
		-F "researcher=AR" \
		-F "target=incoming" \
		http://10.100.10.101:30007/models/upload-direct

start-federation:
	curl -X POST -H "Content-Type: application/json" -d '{"continue_training": "false"}' http://10.100.10.101:30007/start

deploy-services:
	cd scripts && ./deploy-training-api.sh && ./deploy-training-system.sh && kubectl apply -f ../observer/observer.yaml && kubectl apply -f ../infra

delete-services:
	kubectl delete pods --all && kubectl delete deployments --all && kubectl delete pvc --all

clear-flower:
	kubectl delete pod -l app | grep '^flower-' || true