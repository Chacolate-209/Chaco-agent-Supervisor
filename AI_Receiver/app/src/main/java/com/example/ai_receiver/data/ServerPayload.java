package com.example.ai_receiver.data;

/** A decoded server body that can signal a business failure despite an HTTP 2xx response. */
public interface ServerPayload {
    boolean isServerSuccess();
}
