package com.example.ai_receiver.ui.agentworkbench;

import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.ImageView;
import android.widget.TextView;

import androidx.annotation.NonNull;
import androidx.recyclerview.widget.RecyclerView;

import com.example.ai_receiver.R;

import java.util.ArrayList;
import java.util.List;

public class WorkbenchMessageAdapter extends RecyclerView.Adapter<WorkbenchMessageAdapter.MessageViewHolder> {
    private static final int TYPE_ASSISTANT = 1;
    private static final int TYPE_USER = 2;

    public interface OnStopListener {
        void onStop(String runId);
    }

    private final List<WorkbenchMessage> messages = new ArrayList<>();
    private final OnStopListener stopListener;

    public WorkbenchMessageAdapter() {
        this(null);
    }

    public WorkbenchMessageAdapter(OnStopListener stopListener) {
        this.stopListener = stopListener;
    }

    public void submitList(List<WorkbenchMessage> nextMessages) {
        messages.clear();
        if (nextMessages != null) {
            messages.addAll(nextMessages);
        }
        notifyDataSetChanged();
    }

    public void addMessage(WorkbenchMessage message) {
        if (message == null) {
            return;
        }
        messages.add(message);
        notifyItemInserted(messages.size() - 1);
    }

    @Override
    public int getItemViewType(int position) {
        return messages.get(position).isUser() ? TYPE_USER : TYPE_ASSISTANT;
    }

    @NonNull
    @Override
    public MessageViewHolder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
        int layoutId = viewType == TYPE_USER ? R.layout.item_workbench_message_user : R.layout.item_workbench_message_ai;
        View view = LayoutInflater.from(parent.getContext()).inflate(layoutId, parent, false);
        return new MessageViewHolder(view);
    }

    @Override
    public void onBindViewHolder(@NonNull MessageViewHolder holder, int position) {
        WorkbenchMessage message = messages.get(position);
        holder.contentText.setText(message.content);
        holder.metaText.setText(message.meta);
        if (holder.statusText != null) {
            if (message.status == null || message.status.isEmpty()) {
                holder.statusText.setVisibility(View.GONE);
            } else {
                holder.statusText.setVisibility(View.VISIBLE);
                holder.statusText.setText(message.status);
            }
        }
        if (holder.stopButton != null) {
            boolean visible = !message.isUser() && message.stoppable && stopListener != null
                    && message.runId != null && !message.runId.isEmpty();
            holder.stopButton.setVisibility(visible ? View.VISIBLE : View.GONE);
            holder.stopButton.setOnClickListener(visible
                    ? v -> stopListener.onStop(message.runId)
                    : null);
        }
        if (message.isUser()) {
            holder.avatarView.setImageResource(R.drawable.ic_person);
        } else {
            WorkbenchAvatarLoader.load(holder.avatarView, message.avatarUrl, R.drawable.ic_ai_assistant);
        }
    }

    @Override
    public int getItemCount() {
        return messages.size();
    }

    static class MessageViewHolder extends RecyclerView.ViewHolder {
        final ImageView avatarView;
        final TextView metaText;
        final TextView contentText;
        final TextView statusText;
        final com.google.android.material.button.MaterialButton stopButton;

        MessageViewHolder(@NonNull View itemView) {
            super(itemView);
            avatarView = itemView.findViewById(R.id.messageAvatar);
            metaText = itemView.findViewById(R.id.messageMeta);
            contentText = itemView.findViewById(R.id.messageContent);
            statusText = itemView.findViewById(R.id.messageStatus);
            stopButton = itemView.findViewById(R.id.btnStopMessage);
        }
    }
}