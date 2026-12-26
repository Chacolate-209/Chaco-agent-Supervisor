package com.example.ai_receiver.message;

public class ChatRequest {
    private String message;
    // Keep server/client IDs consistent so SSE can attach to the right stream.
    // Field name uses snake_case to match backend `client_id`.
    private String client_id;
    private String conversation_id;

    public ChatRequest(String message) {
        this(message, null, null);
    }

    public ChatRequest(String message, String clientId, String conversationId) {
        this.message = message;
        this.client_id = clientId;
        this.conversation_id = conversationId;
    }

    public String getMessage(){
        return message;
    }

    public String getClient_id() {
        return client_id;
    }

    public String getConversation_id() {
        return conversation_id;
    }
}
