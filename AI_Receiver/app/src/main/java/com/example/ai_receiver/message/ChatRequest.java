package com.example.ai_receiver.message;

public class ChatRequest {
    private String message;
    private int chatMode;
    // Keep server/client IDs consistent so SSE can attach to the right stream.
    // Field name uses snake_case to match backend `client_id`.
    private String client_id;

    public ChatRequest(String message, int chatMode) {
        this(message, chatMode, null);
    }

    public ChatRequest(String message, int chatMode, String clientId) {
        this.message = message;
        this.chatMode = chatMode;
        this.client_id = clientId;
    }
    public int getChatMode() {
        return chatMode;
    }

    public String getMessage(){
        return message;
    }

    public String getClient_id() {
        return client_id;
    }
}
