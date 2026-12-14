package com.example.ai_receiver.message;

public class ChatRequest {
    private String message;
    private int chatMode;
    // Keep server/client IDs consistent so SSE can attach to the right stream.
    // Field name uses snake_case to match backend `client_id`.
    private String client_id;
    private String conversation_id;

    public ChatRequest(String message, int chatMode) {
        this(message, chatMode, null, null);
    }

    public ChatRequest(String message, int chatMode, String clientId) {
        this(message, chatMode, clientId, null);
    }

    public ChatRequest(String message, int chatMode, String clientId, String conversationId) {
        this.message = message;
        this.chatMode = chatMode;
        this.client_id = clientId;
        this.conversation_id = conversationId;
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

    public String getConversation_id() {
        return conversation_id;
    }
}
