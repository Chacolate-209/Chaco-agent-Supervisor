package com.example.ai_receiver.utils;

import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.TimeZone;

/** Wire-format helpers shared by mobile payloads. */
public final class TimeFormats {

    private TimeFormats() {
    }

    /**
     * Local timestamp with an explicit offset, e.g. {@code 2026-11-27T15:30:00+08:00}.
     * The host parses ISO-8601; the offset keeps the instant unambiguous.
     */
    public static String localIso8601() {
        Date now = new Date();
        TimeZone zone = TimeZone.getDefault();
        SimpleDateFormat formatter = new SimpleDateFormat("yyyy-MM-dd'T'HH:mm:ss", Locale.US);
        formatter.setTimeZone(zone);
        int offsetMinutes = zone.getOffset(now.getTime()) / 60000;
        String sign = offsetMinutes >= 0 ? "+" : "-";
        int absMinutes = Math.abs(offsetMinutes);
        String offset = String.format(Locale.US, "%s%02d:%02d", sign, absMinutes / 60, absMinutes % 60);
        return formatter.format(now) + offset;
    }
}
