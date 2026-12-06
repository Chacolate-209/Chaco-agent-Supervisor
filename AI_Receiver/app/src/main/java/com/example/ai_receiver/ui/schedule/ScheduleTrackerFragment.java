package com.example.ai_receiver.ui.schedule;

import android.content.Context;
import android.content.SharedPreferences;
import android.os.Bundle;
import android.os.Handler;
import android.os.SystemClock;
import android.view.LayoutInflater;
import android.view.View;
import android.view.ViewGroup;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.Chronometer;
import android.widget.EditText;
import android.widget.Toast;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.fragment.app.Fragment;

import com.example.ai_receiver.R;
import com.example.ai_receiver.api.ApiClient;
import com.example.ai_receiver.api.ApiService;
import com.example.ai_receiver.network.NetworkError;
import com.example.ai_receiver.utils.TimeFormats;

import java.util.HashMap;
import java.util.Locale;
import java.util.Map;
import java.util.concurrent.TimeUnit;

import okhttp3.ResponseBody;
import retrofit2.Call;
import retrofit2.Callback;
import retrofit2.Response;
import retrofit2.Retrofit;
import retrofit2.converter.gson.GsonConverterFactory;

public class ScheduleTrackerFragment extends Fragment {

    private static final String ARG_SCHEDULE_ID = "schedule_id";
    private static final String ARG_TRACK_DATA = "track_data";

    private EditText affairTitleEditText;
    private Chronometer chronometer;
    private Button startButton;
    private Button stopButton;
    private Button saveButton;
    private EditText noteEditText;
    private CheckBox completeScheduleCheckBox;

    private boolean isTracking = false;
    private long startTime = 0;
    private long elapsedTime = 0;

    private String affair;
    private String scheduleId;

    public static ScheduleTrackerFragment newInstance(String scheduleId, String trackData) {
        ScheduleTrackerFragment fragment = new ScheduleTrackerFragment();
        Bundle args = new Bundle();
        args.putString(ARG_SCHEDULE_ID, scheduleId);
        args.putString(ARG_TRACK_DATA, trackData);
        fragment.setArguments(args);
        return fragment;
    }

    @Override
    public void onCreate(@Nullable Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (getArguments() != null) {
            scheduleId = getArguments().getString(ARG_SCHEDULE_ID);
            affair = getArguments().getString(ARG_TRACK_DATA);
        }
    }

    @Nullable
    @Override
    public View onCreateView(@NonNull LayoutInflater inflater, @Nullable ViewGroup container, @Nullable Bundle savedInstanceState) {
        View view = inflater.inflate(R.layout.fragment_schedule_tracker, container, false);

        affairTitleEditText = view.findViewById(R.id.affairTitleEditText);
        chronometer = view.findViewById(R.id.chronometer);
        startButton = view.findViewById(R.id.startButton);
        stopButton = view.findViewById(R.id.stopButton);
        saveButton = view.findViewById(R.id.saveButton);
        noteEditText = view.findViewById(R.id.noteEditText);
        completeScheduleCheckBox = view.findViewById(R.id.completeScheduleCheckBox);

        if (affair != null && !affair.isEmpty()) {
            affairTitleEditText.setText(affair);
        }
        if (completeScheduleCheckBox != null) {
            boolean hasLinkedSchedule = scheduleId != null && !scheduleId.trim().isEmpty();
            completeScheduleCheckBox.setVisibility(hasLinkedSchedule ? View.VISIBLE : View.GONE);
            completeScheduleCheckBox.setChecked(hasLinkedSchedule);
        }

        chronometer.setOnChronometerTickListener(currentChronometer -> {
            long elapsedMillis = SystemClock.elapsedRealtime() - currentChronometer.getBase();
            currentChronometer.setText(formatDuration(elapsedMillis));
        });

        startButton.setOnClickListener(v -> startTracking());
        stopButton.setOnClickListener(v -> stopTracking());
        saveButton.setOnClickListener(v -> saveTracking());
        updateButtonState(false);

        return view;
    }

    private void startTracking() {
        if (isTracking) {
            return;
        }
        isTracking = true;
        startTime = SystemClock.elapsedRealtime();
        chronometer.setBase(startTime);
        chronometer.start();
        updateButtonState(true);
    }

    private void stopTracking() {
        if (!isTracking) {
            return;
        }
        isTracking = false;
        chronometer.stop();
        elapsedTime = SystemClock.elapsedRealtime() - startTime;
        updateButtonState(false);
    }

    private void saveTracking() {
        if (elapsedTime == 0 && isTracking) {
            stopTracking();
        }

        if (elapsedTime <= 0) {
            Toast.makeText(getContext(), "请先开始并完成计时", Toast.LENGTH_SHORT).show();
            return;
        }

        String affairText = affairTitleEditText.getText() == null ? "" : affairTitleEditText.getText().toString().trim();
        if (affairText.isEmpty()) {
            Toast.makeText(getContext(), "请输入日程事项名称", Toast.LENGTH_SHORT).show();
            return;
        }

        String note = noteEditText.getText() == null ? "" : noteEditText.getText().toString().trim();
        saveToServer(affairText, TimeUnit.MILLISECONDS.toSeconds(elapsedTime), note);
    }

    private void updateButtonState(boolean isRunning) {
        startButton.setEnabled(!isRunning);
        stopButton.setEnabled(isRunning);
        saveButton.setEnabled(!isRunning && elapsedTime > 0);
    }

    private String formatDuration(long millis) {
        long hours = TimeUnit.MILLISECONDS.toHours(millis);
        long minutes = TimeUnit.MILLISECONDS.toMinutes(millis) % 60;
        long seconds = TimeUnit.MILLISECONDS.toSeconds(millis) % 60;
        return String.format(Locale.getDefault(), "%02d:%02d:%02d", hours, minutes, seconds);
    }

    private void saveToServer(String affair, long durationSeconds, String note) {
        try {
            ApiService apiService = ApiClient.getApiService(requireContext());

            Map<String, Object> trackingData = new HashMap<>();
            trackingData.put("affair", affair);
            trackingData.put("duration_seconds", durationSeconds);
            trackingData.put("note", note);
            trackingData.put("completed_at", TimeFormats.localIso8601());
            trackingData.put("source", "android");
            if (scheduleId != null && !scheduleId.trim().isEmpty()) {
                trackingData.put("schedule_id", scheduleId.trim());
                trackingData.put(
                    "complete_schedule",
                    completeScheduleCheckBox != null && completeScheduleCheckBox.isChecked()
                );
            }

            apiService.saveScheduleTracking(trackingData).enqueue(new Callback<ResponseBody>() {
                @Override
                public void onResponse(Call<ResponseBody> call, Response<ResponseBody> response) {
                    if (!response.isSuccessful()) {
                        if (getActivity() != null) {
                            getActivity().runOnUiThread(() ->
                                Toast.makeText(getContext(), NetworkError.fromResponse(response), Toast.LENGTH_SHORT).show()
                            );
                        }
                        return;
                    }

                    if (getActivity() != null) {
                        getActivity().runOnUiThread(() -> {
                            Toast.makeText(getContext(), "日程跟踪已保存", Toast.LENGTH_SHORT).show();
                            elapsedTime = 0;
                            chronometer.setBase(SystemClock.elapsedRealtime());
                            updateButtonState(false);

                            new Handler().postDelayed(() -> {
                                if (getActivity() != null) {
                                    getActivity().getSupportFragmentManager().popBackStack();
                                }
                            }, 1200);
                        });
                    }
                }

                @Override
                public void onFailure(Call<ResponseBody> call, Throwable t) {
                    if (getActivity() != null) {
                        getActivity().runOnUiThread(() ->
                            Toast.makeText(getContext(), NetworkError.fromThrowable(t), Toast.LENGTH_SHORT).show()
                        );
                    }
                }
            });
        } catch (Exception e) {
            Toast.makeText(getContext(), "创建请求失败: " + e.getMessage(), Toast.LENGTH_SHORT).show();
        }
    }
}
