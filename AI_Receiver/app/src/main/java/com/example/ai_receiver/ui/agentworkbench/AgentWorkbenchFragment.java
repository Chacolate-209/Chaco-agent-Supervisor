package com.example.ai_receiver.ui.agentworkbench;

import android.app.AlertDialog;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.EditText;
import android.widget.TextView;
import android.widget.ProgressBar;
import android.widget.TextView;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.appcompat.widget.AppCompatImageButton;
import androidx.fragment.app.Fragment;
import androidx.recyclerview.widget.LinearLayoutManager;
import androidx.recyclerview.widget.RecyclerView;

import com.example.ai_receiver.R;
import com.example.ai_receiver.data.workbench.WorkbenchModels;
import com.example.ai_receiver.data.workbench.WorkbenchRepository;

import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.Collections;
import java.util.List;
import java.util.Locale;

public class AgentWorkbenchFragment extends Fragment {
    private static final int RUN_LIMIT = 80;
    private static final long POLL_INTERVAL_MS = 2500L;

    private WorkbenchRepository workbenchRepository;
    private WorkbenchRoleAdapter roleAdapter;
    private WorkbenchMessageAdapter messageAdapter;
    private final List<WorkbenchProfile> profiles = new ArrayList<>();
    private final List<WorkbenchModels.Conversation> conversations = new ArrayList<>();
    private final Handler handler = new Handler(Looper.getMainLooper());

    private RecyclerView roleRecyclerView;
    private RecyclerView messageRecyclerView;
    private EditText messageInput;
    private AppCompatImageButton sendButton;
    private ProgressBar loadingIndicator;
    private TextView emptyText;
    private TextView titleText;
    private TextView subtitleText;
    private TextView conversationButton;
    private String pendingAgentId = "";
    private String pendingConversationId = "";
    private WorkbenchModels.Conversation pendingConversation;

    private WorkbenchProfile selectedProfile;
    private String selectedConversationId = "";
    private boolean running = false;
    private Runnable pollRunnable;

    @Nullable
    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, @Nullable ViewGroup container, @Nullable Bundle savedInstanceState) {
        View root = inflater.inflate(R.layout.fragment_agent_workbench, container, false);
        workbenchRepository = new WorkbenchRepository(requireContext());
        bindViews(root);
        android.content.Intent launchIntent = requireActivity().getIntent();
        if (launchIntent != null) {
            pendingAgentId = launchIntent.getStringExtra("agent_id") == null ? "" : launchIntent.getStringExtra("agent_id");
            pendingConversationId = launchIntent.getStringExtra("conversation_id") == null ? "" : launchIntent.getStringExtra("conversation_id");
        }
        setupLists();
        sendButton.setOnClickListener(v -> sendMessage());
        loadProfiles();
        return root;
    }

    @Override
    public void onDestroyView() {
        stopPolling();
        super.onDestroyView();
    }

    private void bindViews(View root) {
        roleRecyclerView = root.findViewById(R.id.roleRecyclerView);
        messageRecyclerView = root.findViewById(R.id.messageRecyclerView);
        messageInput = root.findViewById(R.id.messageEditText);
        sendButton = root.findViewById(R.id.sendButton);
        loadingIndicator = root.findViewById(R.id.loadingIndicator);
        emptyText = root.findViewById(R.id.emptyText);
        titleText = root.findViewById(R.id.titleText);
        subtitleText = root.findViewById(R.id.subtitleText);
        conversationButton = root.findViewById(R.id.conversationButton);
        conversationButton.setOnClickListener(v -> showConversationPicker());
    }

    private void setupLists() {
        roleAdapter = new WorkbenchRoleAdapter(this::selectProfile);
        LinearLayoutManager roleLayoutManager = new LinearLayoutManager(requireContext(), LinearLayoutManager.HORIZONTAL, false);
        roleRecyclerView.setLayoutManager(roleLayoutManager);
        roleRecyclerView.setAdapter(roleAdapter);

        messageAdapter = new WorkbenchMessageAdapter(this::stopRun);
        LinearLayoutManager messageLayoutManager = new LinearLayoutManager(requireContext());
        messageRecyclerView.setLayoutManager(messageLayoutManager);
        messageRecyclerView.setAdapter(messageAdapter);
    }

    private void loadProfiles() {
        setLoading(true);
        workbenchRepository.loadProfiles(result -> {
            setLoading(false);
            if (!result.isSuccess()) {
                showError(result.getErrorMessage());
                return;
            }
            profiles.clear();
            for (WorkbenchModels.Profile item : result.getData().profiles) {
                if (item != null && item.id != null && !item.id.trim().isEmpty()) {
                    String name = item.name == null || item.name.trim().isEmpty() ? item.id : item.name;
                    String subtitle = firstNonEmpty(
                            item.duties == null ? "" : item.duties.trim(),
                            item.coreGoal == null ? "" : item.coreGoal.trim(),
                            "未配置能力");
                    String avatarUrl = firstNonEmpty(item.avatarUrl, item.avatar == null ? "" : item.avatar.url);
                    profiles.add(new WorkbenchProfile(
                            item.id, name, subtitle, avatarUrl, item.coreGoal, item.conversationId));
                }
            }
            roleAdapter.submitList(profiles);
            if (profiles.isEmpty()) {
                selectedProfile = null;
                updateHeader();
                showEmpty("主机端还没有创建角色");
            } else if (!pendingAgentId.isEmpty()) {
                String targetAgent = pendingAgentId;
                String targetConversation = pendingConversationId;
                pendingAgentId = "";
                pendingConversationId = "";
                WorkbenchProfile match = null;
                for (WorkbenchProfile item : profiles) {
                    if (item.id.equals(targetAgent)) {
                        match = item;
                        break;
                    }
                }
                selectProfile(match == null ? profiles.get(0) : match, targetConversation);
            } else {
                selectProfile(profiles.get(0));
            }
        });
    }

    private void selectProfile(WorkbenchProfile profile) {
        selectProfile(profile, "");
    }

    private void selectProfile(WorkbenchProfile profile, String conversationOverride) {
        if (profile == null) {
            return;
        }
        if (selectedProfile == null || !profile.id.equals(selectedProfile.id)) {
            conversations.clear();
            pendingConversation = null;
        }
        selectedProfile = profile;
        // Share the role's conversation/session with desktop instead of
        // creating a mobile-only thread.
        selectedConversationId = firstNonEmpty(conversationOverride, profile.conversationId, profile.id);
        roleAdapter.setSelectedId(profile.id);
        updateHeader();
        messageAdapter.submitList(new ArrayList<>());
        showEmpty("正在加载对话...");
        stopPolling();
        loadConversations();
        loadRuns(false);
    }

    private void loadConversations() {
        if (selectedProfile == null) {
            return;
        }
        WorkbenchProfile requested = selectedProfile;
        workbenchRepository.loadConversations(requested.id, result -> {
            if (getView() == null || selectedProfile != requested) return;
            if (!result.isSuccess()) {
                Toast.makeText(requireContext(), result.getErrorMessage(), Toast.LENGTH_SHORT).show();
                return;
            }
            conversations.clear();
            conversations.addAll(result.getData().conversations);
            if (pendingConversation != null) {
                boolean exists = false;
                for (WorkbenchModels.Conversation item : conversations) {
                    if (pendingConversation.conversationId.equals(item.conversationId)) {
                        exists = true;
                        break;
                    }
                }
                if (exists) {
                    pendingConversation = null;
                } else {
                    conversations.add(0, pendingConversation);
                }
            }
            updateConversationButton();
        });
    }

    private void updateConversationButton() {
        if (conversationButton == null) {
            return;
        }
        if (selectedProfile == null) {
            conversationButton.setVisibility(View.GONE);
            return;
        }
        String title = "";
        for (WorkbenchModels.Conversation item : conversations) {
            if (item != null && selectedConversationId.equals(item.conversationId)) {
                title = item.title == null ? "" : item.title.trim();
                break;
            }
        }
        conversationButton.setText("会话 · " + (title.isEmpty() ? "默认" : title) + " ▾");
        conversationButton.setVisibility(View.VISIBLE);
    }

    private void showConversationPicker() {
        if (selectedProfile == null) {
            return;
        }
        String[] labels = new String[conversations.size()];
        for (int i = 0; i < conversations.size(); i++) {
            WorkbenchModels.Conversation item = conversations.get(i);
            String title = item.title == null || item.title.trim().isEmpty() ? item.conversationId : item.title.trim();
            if (item == pendingConversation) {
                title = title + "（未发送）";
            }
            labels[i] = title;
        }
        AlertDialog.Builder builder = new AlertDialog.Builder(requireContext())
                .setTitle("切换会话")
                .setPositiveButton("新建会话", (dialog, which) -> createConversation())
                .setNegativeButton("取消", null);
        if (labels.length > 0) {
            builder.setItems(labels, (dialog, which) -> {
                String next = conversations.get(which).conversationId;
                if (next != null && !next.equals(selectedConversationId)) {
                    selectedConversationId = next;
                    messageAdapter.submitList(new ArrayList<>());
                    updateConversationButton();
                    stopPolling();
                    loadRuns(false);
                }
            });
        }
        builder.show();
    }

    private void createConversation() {
        if (selectedProfile == null) {
            return;
        }
        // Same convention as the desktop: the conversation is materialized by
        // the first run, so keep it client-side until the server lists it.
        String stamp = new SimpleDateFormat("yyyyMMddHHmmss", Locale.US).format(new Date());
        WorkbenchModels.Conversation fresh = new WorkbenchModels.Conversation();
        fresh.conversationId = "manual:" + selectedProfile.id + ":" + stamp;
        fresh.title = "任务会话 " + stamp.substring(8, 12);
        if (pendingConversation != null) {
            conversations.remove(pendingConversation);
        }
        pendingConversation = fresh;
        conversations.add(0, fresh);
        selectedConversationId = fresh.conversationId;
        messageAdapter.submitList(new ArrayList<>());
        showEmpty("新会话：发第一条消息后创建");
        updateConversationButton();
        stopPolling();
        loadRuns(false);
    }

    private void stopRun(String runId) {
        if (runId == null || runId.isEmpty()) {
            return;
        }
        workbenchRepository.stopRun(runId, result -> {
            if (!isAdded()) {
                return;
            }
            if (!result.isSuccess()) {
                Toast.makeText(requireContext(), result.getErrorMessage(), Toast.LENGTH_SHORT).show();
                return;
            }
            Toast.makeText(requireContext(), "已请求停止", Toast.LENGTH_SHORT).show();
            loadRuns(false);
        });
    }

    private void updateHeader() {
        if (selectedProfile == null) {
            titleText.setText("协作角色");
            subtitleText.setText("选择一个角色后开始对话");
            return;
        }
        titleText.setText(selectedProfile.name);
        subtitleText.setText(selectedProfile.subtitle);
        updateConversationButton();
    }

    private void loadRuns(boolean fromPoll) {
        if (selectedProfile == null) {
            return;
        }
        WorkbenchProfile requested = selectedProfile;
        String conversation = selectedConversationId;
        workbenchRepository.loadRuns(requested.id, conversation, RUN_LIMIT, result -> {
            if (getView() == null || selectedProfile != requested || !conversation.equals(selectedConversationId)) return;
            if (!result.isSuccess()) {
                if (!fromPoll) {
                    showError(result.getErrorMessage());
                }
                if (running) schedulePoll();
                return;
            }
            List<WorkbenchModels.Run> runs = new ArrayList<>(result.getData().runs);
            Collections.sort(runs, (left, right) -> left.createdAt.compareTo(right.createdAt));
            List<WorkbenchMessage> messages = buildMessages(runs);
            messageAdapter.submitList(messages);
            emptyText.setVisibility(messages.isEmpty() ? View.VISIBLE : View.GONE);
            if (messages.isEmpty()) {
                boolean isPending = pendingConversation != null
                        && selectedConversationId.equals(pendingConversation.conversationId);
                emptyText.setText(isPending ? "新会话：发第一条消息后创建" : "当前角色还没有对话");
            }
            scrollMessagesToBottom();
            setRunning(hasActiveRun(runs));
            if (running) {
                schedulePoll();
            } else if (fromPoll) {
                stopPolling();
            }
        });
    }

    private List<WorkbenchMessage> buildMessages(List<WorkbenchModels.Run> runs) {
        List<WorkbenchMessage> messages = new ArrayList<>();
        for (WorkbenchModels.Run run : runs) {
            String runId = firstNonEmpty(run.runId, String.valueOf(messages.size()));
            String createdAt = formatTime(run.createdAt);
            String updatedAt = formatTime(firstNonEmpty(run.updatedAt, run.createdAt));
            String userText = firstNonEmpty(run.userMessage, run.task);
            if (!userText.isEmpty()) {
                messages.add(new WorkbenchMessage(runId + "-user", "user", userText, "我 · " + createdAt, "", ""));
            }
            String status = run.status;
            String assistantText = runDisplayText(run);
            if (!assistantText.isEmpty() || isActiveStatus(status)) {
                boolean active = isActiveStatus(status) && !runId.isEmpty();
                messages.add(new WorkbenchMessage(
                        runId + "-assistant",
                        "assistant",
                        assistantText.isEmpty() ? "正在处理..." : assistantText,
                        selectedProfile.name + " · " + updatedAt,
                        selectedProfile.avatarUrl,
                        statusLabel(status),
                        runId,
                        active
                ));
            }
        }
        return messages;
    }

    private void sendMessage() {
        if (selectedProfile == null) {
            Toast.makeText(requireContext(), "请先选择角色", Toast.LENGTH_SHORT).show();
            return;
        }
        String text = messageInput.getText().toString().trim();
        if (text.isEmpty() || running) {
            return;
        }
        messageInput.setText("");
        long now = System.currentTimeMillis();
        messageAdapter.addMessage(new WorkbenchMessage("local-user-" + now, "user", text, "我 · 刚刚", "", ""));
        messageAdapter.addMessage(new WorkbenchMessage("local-ai-" + now, "assistant", "已接收，等待处理", selectedProfile.name + " · 刚刚", selectedProfile.avatarUrl, "排队中"));
        scrollMessagesToBottom();
        setRunning(true);

        workbenchRepository.sendMessage(selectedProfile.id, text, selectedConversationId, result -> {
            if (!result.isSuccess()) {
                setRunning(false);
                messageInput.setText(text);
                showError(result.getErrorMessage());
                loadRuns(false);
                return;
            }
            loadConversations();
            loadRuns(false);
            schedulePoll();
        });
    }

    private void schedulePoll() {
        if (pollRunnable != null) {
            return;
        }
        pollRunnable = () -> {
            pollRunnable = null;
            if (selectedProfile != null && running) {
                loadRuns(true);
            }
        };
        handler.postDelayed(pollRunnable, POLL_INTERVAL_MS);
    }

    private void stopPolling() {
        if (pollRunnable != null) {
            handler.removeCallbacks(pollRunnable);
            pollRunnable = null;
        }
    }

    private boolean hasActiveRun(List<WorkbenchModels.Run> runs) {
        for (WorkbenchModels.Run run : runs) {
            if (isActiveStatus(run.status)) {
                return true;
            }
        }
        return false;
    }

    private void setRunning(boolean nextRunning) {
        running = nextRunning;
        sendButton.setEnabled(!running && selectedProfile != null);
        messageInput.setEnabled(selectedProfile != null && !running);
        loadingIndicator.setVisibility(running ? View.VISIBLE : View.GONE);
    }

    private void setLoading(boolean loading) {
        loadingIndicator.setVisibility(loading ? View.VISIBLE : View.GONE);
    }

    private void showEmpty(String text) {
        emptyText.setText(text);
        emptyText.setVisibility(View.VISIBLE);
    }

    private void showError(String text) {
        if (!isAdded()) {
            return;
        }
        Toast.makeText(requireContext(), text, Toast.LENGTH_SHORT).show();
        emptyText.setText(text);
        emptyText.setVisibility(View.VISIBLE);
    }

    private void scrollMessagesToBottom() {
        messageRecyclerView.post(() -> {
            int count = messageAdapter.getItemCount();
            if (count > 0) {
                messageRecyclerView.smoothScrollToPosition(count - 1);
            }
        });
    }

    private static String runDisplayText(WorkbenchModels.Run run) {
        String status = run.status == null ? "" : run.status.toLowerCase();
        if ("completed".equals(status)) {
            return firstNonEmpty(run.assistantMessage, run.finalText, run.finalAnswer, run.result, run.message);
        }
        if ("failed".equals(status)) {
            return firstNonEmpty(run.error, run.message, "处理失败");
        }
        if ("queued".equals(status)) {
            return "已接收，等待处理";
        }
        if ("running".equals(status)) {
            return "正在理解请求并执行";
        }
        return firstNonEmpty(run.assistantMessage, run.finalText, run.finalAnswer, run.result, run.message);
    }

    private static boolean isActiveStatus(String status) {
        String key = status == null ? "" : status.toLowerCase();
        return "queued".equals(key) || "running".equals(key);
    }

    private static String statusLabel(String status) {
        String key = status == null ? "" : status.toLowerCase();
        if ("queued".equals(key)) return "排队中";
        if ("running".equals(key)) return "处理中";
        if ("completed".equals(key)) return "已完成";
        if ("failed".equals(key)) return "失败";
        return "";
    }

    private static String firstNonEmpty(String... values) {
        if (values == null) {
            return "";
        }
        for (String value : values) {
            if (value != null && !value.trim().isEmpty()) {
                return value.trim();
            }
        }
        return "";
    }

    private static String formatTime(String value) {
        if (value == null || value.trim().isEmpty()) {
            return "-";
        }
        String text = value.trim().replace('T', ' ');
        return text.length() > 19 ? text.substring(0, 19) : text;
    }
}
