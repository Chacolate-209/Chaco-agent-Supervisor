package com.example.ai_receiver.data;

/** Result exposed by repositories; UI code never has to inspect Retrofit responses. */
public final class ApiResult<T> {
    private final T data;
    private final String errorMessage;
    private final int statusCode;
    private final Throwable cause;

    private ApiResult(T data, String errorMessage, int statusCode, Throwable cause) {
        this.data = data;
        this.errorMessage = errorMessage;
        this.statusCode = statusCode;
        this.cause = cause;
    }

    public static <T> ApiResult<T> success(T data) {
        return new ApiResult<>(data, "", 200, null);
    }

    public static <T> ApiResult<T> failure(String errorMessage, int statusCode, Throwable cause) {
        return new ApiResult<>(null, errorMessage, statusCode, cause);
    }

    public boolean isSuccess() {
        return data != null && errorMessage.isEmpty();
    }

    public T getData() {
        return data;
    }

    public String getErrorMessage() {
        return errorMessage;
    }

    public int getStatusCode() {
        return statusCode;
    }

    public Throwable getCause() {
        return cause;
    }
}
