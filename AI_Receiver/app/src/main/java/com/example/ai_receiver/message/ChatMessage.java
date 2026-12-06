package com.example.ai_receiver.message;

import java.util.ArrayList;
import java.util.List;

public class ChatMessage {
    private List<String> texts = new ArrayList<>();
    private List<String> messageTypes = new ArrayList<>();
    private String role;
    private long bubbleId;
    private String trackData;
    private String scheduleId;
    private boolean isHidden = false;

    public ChatMessage(String text, String role) {
        this.texts.add(text);
        this.messageTypes.add("message");
        this.role = role;
        this.bubbleId = System.currentTimeMillis();
    }

    public ChatMessage(String text) {
        this.texts.add(text);
        this.messageTypes.add("message");
        this.role = "ai";
        this.bubbleId = System.currentTimeMillis();
    }

    public ChatMessage(List<String> texts, List<String> messageTypes, String role, long bubbleId) {
        this.texts = texts != null ? texts : new ArrayList<>();
        this.messageTypes = messageTypes != null ? messageTypes : new ArrayList<>();
        this.role = role;
        this.bubbleId = bubbleId;
    }

    public ChatMessage(long bubbleId) {
        this.bubbleId = bubbleId;
    }

    public void addMessage(String text, String messageType) {
        this.texts.add(text);
        this.messageTypes.add(messageType);
    }

    public List<String> getTexts() {
        return texts;
    }

    public void setTexts(List<String> texts) {
        this.texts = texts != null ? texts : new ArrayList<>();
    }

    public List<String> getMessageTypes() {
        return messageTypes;
    }

    public void setMessageTypes(List<String> messageTypes) {
        this.messageTypes = messageTypes != null ? messageTypes : new ArrayList<>();
    }

    public String getRole() {
        return role;
    }

    public void setRole(String role) {
        this.role = role;
    }

    public long getBubbleId() {
        return bubbleId;
    }

    public void setBubbleId(long bubbleId) {
        this.bubbleId = bubbleId;
    }

    public String getTrackData() {
        return trackData;
    }

    public void setTrackData(String trackData) {
        this.trackData = trackData;
    }

    public String getScheduleId() {
        return scheduleId;
    }

    public void setScheduleId(String scheduleId) {
        this.scheduleId = scheduleId;
    }

    public boolean isHidden() {
        return isHidden;
    }

    public void setHidden(boolean hidden) {
        isHidden = hidden;
    }
}
