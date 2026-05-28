import mlflow


def main() -> None:
    mlflow.set_tracking_uri("http://127.0.0.1:5000")
    mlflow.set_experiment("traffic-gap-recovery")

    with mlflow.start_run(run_name="smoke-test"):
        mlflow.log_param("model_name", "linear_interpolation_imputer")
        mlflow.log_param("gap_size", 10)
        mlflow.log_param("window_size", 24)

        mlflow.log_metric("mae", 12.5)
        mlflow.log_metric("rmse", 20.1)

        print("MLflow run logged successfully")


if __name__ == "__main__":
    main()