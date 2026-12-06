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

public class WorkbenchRoleAdapter extends RecyclerView.Adapter<WorkbenchRoleAdapter.RoleViewHolder> {
    public interface OnRoleClickListener {
        void onRoleClick(WorkbenchProfile profile);
    }

    private final List<WorkbenchProfile> profiles = new ArrayList<>();
    private final OnRoleClickListener listener;
    private String selectedId = "";

    public WorkbenchRoleAdapter(OnRoleClickListener listener) {
        this.listener = listener;
    }

    public void submitList(List<WorkbenchProfile> nextProfiles) {
        profiles.clear();
        if (nextProfiles != null) {
            profiles.addAll(nextProfiles);
        }
        notifyDataSetChanged();
    }

    public void setSelectedId(String selectedId) {
        this.selectedId = selectedId == null ? "" : selectedId;
        notifyDataSetChanged();
    }

    @NonNull
    @Override
    public RoleViewHolder onCreateViewHolder(@NonNull ViewGroup parent, int viewType) {
        View view = LayoutInflater.from(parent.getContext()).inflate(R.layout.item_workbench_role, parent, false);
        return new RoleViewHolder(view);
    }

    @Override
    public void onBindViewHolder(@NonNull RoleViewHolder holder, int position) {
        WorkbenchProfile profile = profiles.get(position);
        boolean selected = profile.id.equals(selectedId);
        holder.itemView.setSelected(selected);
        holder.nameText.setText(profile.name);
        holder.subtitleText.setText(profile.subtitle);
        WorkbenchAvatarLoader.load(holder.avatarView, profile.avatarUrl, R.drawable.ic_ai_assistant);
        holder.itemView.setOnClickListener(v -> {
            if (listener != null) {
                listener.onRoleClick(profile);
            }
        });
    }

    @Override
    public int getItemCount() {
        return profiles.size();
    }

    static class RoleViewHolder extends RecyclerView.ViewHolder {
        final ImageView avatarView;
        final TextView nameText;
        final TextView subtitleText;

        RoleViewHolder(@NonNull View itemView) {
            super(itemView);
            avatarView = itemView.findViewById(R.id.roleAvatar);
            nameText = itemView.findViewById(R.id.roleName);
            subtitleText = itemView.findViewById(R.id.roleSubtitle);
        }
    }
}