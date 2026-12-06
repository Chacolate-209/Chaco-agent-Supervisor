package com.example.ai_receiver.data.life;

import android.content.Context;

import com.example.ai_receiver.api.ApiClient;
import com.example.ai_receiver.data.RepositoryCallback;
import com.example.ai_receiver.data.RepositorySupport;

/** Entry point for all non-voice life/timeline data operations. */
public final class LifeRepository {
    private final LifeApi api;

    public LifeRepository(Context context) {
        api = ApiClient.createService(context, LifeApi.class);
    }

    public void loadDay(String date, boolean includeFullText, RepositoryCallback<LifeModels.TimelineResponse> callback) {
        RepositorySupport.enqueue(api.getTimeline(date, null, null, includeFullText ? "1" : "0"), callback);
    }

    public void loadRange(String startDate, String endDate, RepositoryCallback<LifeModels.TimelineResponse> callback) {
        RepositorySupport.enqueue(api.getTimeline(null, startDate, endDate, "0"), callback);
    }

    public void createNode(LifeModels.TimelineNodeRequest request, RepositoryCallback<LifeModels.TimelineMutationResponse> callback) {
        RepositorySupport.enqueue(api.createTimelineNode(request), callback);
    }

    public void updateNode(String itemId, LifeModels.TimelineNodeRequest request, RepositoryCallback<LifeModels.TimelineMutationResponse> callback) {
        RepositorySupport.enqueue(api.updateTimelineNode(itemId, request), callback);
    }

    public void deleteNode(String itemId, String eventDate, RepositoryCallback<LifeModels.TimelineMutationResponse> callback) {
        RepositorySupport.enqueue(api.deleteTimelineNode(itemId, eventDate), callback);
    }
}
