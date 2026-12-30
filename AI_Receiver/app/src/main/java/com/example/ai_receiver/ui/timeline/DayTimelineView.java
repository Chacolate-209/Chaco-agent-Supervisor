package com.example.ai_receiver.ui.timeline;

import android.content.Context;
import android.graphics.Canvas;
import android.graphics.DashPathEffect;
import android.graphics.Paint;
import android.graphics.RectF;
import android.util.AttributeSet;
import android.util.TypedValue;
import android.view.GestureDetector;
import android.view.MotionEvent;
import android.view.ScaleGestureDetector;
import android.view.View;
import android.widget.OverScroller;

import androidx.annotation.NonNull;
import androidx.annotation.Nullable;
import androidx.core.content.ContextCompat;

import com.example.ai_receiver.R;

import java.util.ArrayList;
import java.util.List;
import java.util.Locale;

/**
 * Vertical day axis (left) + colored time segments with truncated text cards.
 * Long-press + drag creates a range; tap opens node; edge drag resizes.
 */
public class DayTimelineView extends View {

    public interface Listener {
        void onNodeClick(@NonNull TimelineNode node);

        void onCreateRange(int startMinutes, int endMinutes);

        void onResizeNode(@NonNull TimelineNode node, int startMinutes, int endMinutes);
    }

    private static final int MINUTES_DAY = 24 * 60;
    private static final float MIN_PX_PER_MIN = 0.9f;
    private static final float MAX_PX_PER_MIN = 4.5f;

    private final Paint axisPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint hourPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint nowPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint segPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint cardPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint textPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint timePaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final Paint draftPaint = new Paint(Paint.ANTI_ALIAS_FLAG);
    private final RectF tmp = new RectF();

    private final List<TimelineNode> nodes = new ArrayList<>();
    private final int[] palette = new int[8];

    private float pxPerMin = 1.6f;
    private float scrollY = 0f;
    private float contentHeight = 0f;
    private float axisWidth;
    private float leftPad;
    private float rightPad;
    private float cardRadius;
    private float handleHit;

    @Nullable
    private Listener listener;
    @Nullable
    private String focusDate; // yyyy-MM-dd for "now" line

    private final OverScroller scroller;
    private final GestureDetector gestureDetector;
    private final ScaleGestureDetector scaleDetector;

    // long-press create
    private boolean creating;
    private int createStartMin;
    private int createEndMin;
    private boolean longPressArmed;

    // resize
    @Nullable
    private TimelineNode resizeNode;
    private boolean resizeStartEdge;
    private int resizeOrigStart;
    private int resizeOrigEnd;

    public DayTimelineView(Context context) {
        this(context, null);
    }

    public DayTimelineView(Context context, @Nullable AttributeSet attrs) {
        this(context, attrs, 0);
    }

    public DayTimelineView(Context context, @Nullable AttributeSet attrs, int defStyleAttr) {
        super(context, attrs, defStyleAttr);
        scroller = new OverScroller(context);
        axisWidth = dp(52);
        leftPad = dp(8);
        rightPad = dp(10);
        cardRadius = dp(4);
        handleHit = dp(14);

        axisPaint.setColor(ContextCompat.getColor(context, R.color.ai_outline));
        axisPaint.setStrokeWidth(dp(2));
        hourPaint.setColor(ContextCompat.getColor(context, R.color.ai_muted));
        hourPaint.setTextSize(sp(11));
        hourPaint.setTextAlign(Paint.Align.RIGHT);
        nowPaint.setColor(ContextCompat.getColor(context, R.color.ai_error));
        nowPaint.setStrokeWidth(dp(1.5f));
        cardPaint.setColor(ContextCompat.getColor(context, R.color.ai_surface_elevated));
        textPaint.setColor(ContextCompat.getColor(context, R.color.ai_on_surface));
        textPaint.setTextSize(sp(13));
        timePaint.setColor(ContextCompat.getColor(context, R.color.ai_on_surface_muted));
        timePaint.setTextSize(sp(11));
        draftPaint.setColor(ContextCompat.getColor(context, R.color.ai_ripple));
        draftPaint.setStyle(Paint.Style.FILL);

        palette[0] = ContextCompat.getColor(context, R.color.tl_c0);
        palette[1] = ContextCompat.getColor(context, R.color.tl_c1);
        palette[2] = ContextCompat.getColor(context, R.color.tl_c2);
        palette[3] = ContextCompat.getColor(context, R.color.tl_c3);
        palette[4] = ContextCompat.getColor(context, R.color.tl_c4);
        palette[5] = ContextCompat.getColor(context, R.color.tl_c5);
        palette[6] = ContextCompat.getColor(context, R.color.tl_c6);
        palette[7] = ContextCompat.getColor(context, R.color.tl_c7);

        gestureDetector = new GestureDetector(context, new GestureDetector.SimpleOnGestureListener() {
            @Override
            public boolean onDown(MotionEvent e) {
                if (!scroller.isFinished()) scroller.abortAnimation();
                return true;
            }

            @Override
            public boolean onScroll(MotionEvent e1, MotionEvent e2, float distanceX, float distanceY) {
                if (creating || resizeNode != null) return false;
                scrollBy(distanceY);
                return true;
            }

            @Override
            public boolean onFling(MotionEvent e1, MotionEvent e2, float velocityX, float velocityY) {
                if (creating || resizeNode != null) return false;
                scroller.fling(0, (int) scrollY, 0, (int) -velocityY,
                        0, 0, 0, Math.max(0, (int) (contentHeight - getHeight())));
                postInvalidateOnAnimation();
                return true;
            }

            @Override
            public boolean onSingleTapUp(MotionEvent e) {
                if (creating) return false;
                TimelineNode hit = hitNode(e.getX(), e.getY());
                if (hit != null && listener != null) {
                    listener.onNodeClick(hit);
                    return true;
                }
                return false;
            }

            @Override
            public void onLongPress(MotionEvent e) {
                int min = yToMinutes(e.getY());
                createStartMin = snap5(min);
                createEndMin = Math.min(MINUTES_DAY, createStartMin + 30);
                creating = true;
                longPressArmed = true;
                invalidate();
            }
        });

        scaleDetector = new ScaleGestureDetector(context, new ScaleGestureDetector.SimpleOnScaleGestureListener() {
            @Override
            public boolean onScale(ScaleGestureDetector detector) {
                float focusY = detector.getFocusY();
                int focusMin = yToMinutes(focusY);
                pxPerMin = Math.max(MIN_PX_PER_MIN, Math.min(MAX_PX_PER_MIN, pxPerMin * detector.getScaleFactor()));
                recomputeContent();
                // keep focus minute under finger
                scrollY = minutesToYContent(focusMin) - focusY;
                clampScroll();
                invalidate();
                return true;
            }
        });

        setClickable(true);
        setLongClickable(true);
    }

    public void setListener(@Nullable Listener listener) {
        this.listener = listener;
    }

    public void setFocusDate(@Nullable String yyyyMmDd) {
        this.focusDate = yyyyMmDd;
        invalidate();
    }

    public void setNodes(@Nullable List<TimelineNode> list) {
        nodes.clear();
        if (list != null) nodes.addAll(list);
        recomputeContent();
        invalidate();
    }

    public void scrollToMinutes(int minutes) {
        recomputeContent();
        scrollY = minutesToYContent(minutes) - getHeight() * 0.35f;
        clampScroll();
        invalidate();
    }

    private void recomputeContent() {
        contentHeight = MINUTES_DAY * pxPerMin + dp(40);
    }

    private float dp(float v) {
        return TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_DIP, v, getResources().getDisplayMetrics());
    }

    private float sp(float v) {
        return TypedValue.applyDimension(TypedValue.COMPLEX_UNIT_SP, v, getResources().getDisplayMetrics());
    }

    private void scrollBy(float dy) {
        scrollY += dy;
        clampScroll();
        invalidate();
    }

    private void clampScroll() {
        float max = Math.max(0f, contentHeight - getHeight());
        if (scrollY < 0) scrollY = 0;
        if (scrollY > max) scrollY = max;
    }

    private float minutesToYContent(int minutes) {
        return dp(16) + minutes * pxPerMin;
    }

    private float minutesToY(int minutes) {
        return minutesToYContent(minutes) - scrollY;
    }

    private int yToMinutes(float y) {
        float contentY = y + scrollY - dp(16);
        int m = Math.round(contentY / pxPerMin);
        return Math.max(0, Math.min(MINUTES_DAY, m));
    }

    private static int snap5(int m) {
        return Math.max(0, Math.min(MINUTES_DAY, (m / 5) * 5));
    }

    private static String hm(int minutes) {
        minutes = Math.max(0, Math.min(MINUTES_DAY - 1, minutes));
        return String.format(Locale.US, "%02d:%02d", minutes / 60, minutes % 60);
    }

    @Nullable
    private TimelineNode hitNode(float x, float y) {
        float left = axisWidth + leftPad;
        float right = getWidth() - rightPad;
        for (int i = nodes.size() - 1; i >= 0; i--) {
            TimelineNode n = nodes.get(i);
            float top = minutesToY(n.startMinutes);
            float bottom = minutesToY(n.endMinutes);
            if (bottom - top < dp(28)) bottom = top + dp(28);
            if (x >= left && x <= right && y >= top && y <= bottom) return n;
        }
        return null;
    }

    @Nullable
    private EdgeHit hitEdge(float x, float y) {
        float left = axisWidth + leftPad;
        float right = getWidth() - rightPad;
        for (int i = nodes.size() - 1; i >= 0; i--) {
            TimelineNode n = nodes.get(i);
            float top = minutesToY(n.startMinutes);
            float bottom = minutesToY(n.endMinutes);
            if (bottom - top < dp(28)) bottom = top + dp(28);
            if (x < left || x > right) continue;
            if (Math.abs(y - top) <= handleHit) {
                EdgeHit h = new EdgeHit();
                h.node = n;
                h.startEdge = true;
                return h;
            }
            if (Math.abs(y - bottom) <= handleHit) {
                EdgeHit h = new EdgeHit();
                h.node = n;
                h.startEdge = false;
                return h;
            }
        }
        return null;
    }

    private static class EdgeHit {
        TimelineNode node;
        boolean startEdge;
    }

    @Override
    protected void onSizeChanged(int w, int h, int oldw, int oldh) {
        super.onSizeChanged(w, h, oldw, oldh);
        recomputeContent();
        clampScroll();
    }

    @Override
    public void computeScroll() {
        if (scroller.computeScrollOffset()) {
            scrollY = scroller.getCurrY();
            clampScroll();
            invalidate();
        }
    }

    @Override
    public boolean onTouchEvent(MotionEvent event) {
        scaleDetector.onTouchEvent(event);
        if (scaleDetector.isInProgress()) {
            return true;
        }

        int action = event.getActionMasked();
        if (action == MotionEvent.ACTION_DOWN) {
            EdgeHit edge = hitEdge(event.getX(), event.getY());
            if (edge != null) {
                resizeNode = edge.node;
                resizeStartEdge = edge.startEdge;
                resizeOrigStart = edge.node.startMinutes;
                resizeOrigEnd = edge.node.endMinutes;
                getParent().requestDisallowInterceptTouchEvent(true);
                return true;
            }
        }

        if (resizeNode != null) {
            if (action == MotionEvent.ACTION_MOVE) {
                int m = snap5(yToMinutes(event.getY()));
                if (resizeStartEdge) {
                    resizeNode.startMinutes = Math.min(m, resizeNode.endMinutes - 10);
                    resizeNode.timeStart = hm(resizeNode.startMinutes);
                } else {
                    resizeNode.endMinutes = Math.max(m, resizeNode.startMinutes + 10);
                    resizeNode.timeEnd = hm(resizeNode.endMinutes);
                }
                invalidate();
                return true;
            }
            if (action == MotionEvent.ACTION_UP || action == MotionEvent.ACTION_CANCEL) {
                TimelineNode n = resizeNode;
                resizeNode = null;
                if (n != null && listener != null
                        && (n.startMinutes != resizeOrigStart || n.endMinutes != resizeOrigEnd)) {
                    listener.onResizeNode(n, n.startMinutes, n.endMinutes);
                }
                invalidate();
                return true;
            }
        }

        if (creating) {
            if (action == MotionEvent.ACTION_MOVE) {
                int m = snap5(yToMinutes(event.getY()));
                if (m >= createStartMin) {
                    createEndMin = Math.max(createStartMin + 10, m);
                } else {
                    createEndMin = createStartMin;
                    createStartMin = Math.min(createEndMin - 10, m);
                    if (createStartMin < 0) createStartMin = 0;
                }
                invalidate();
                return true;
            }
            if (action == MotionEvent.ACTION_UP || action == MotionEvent.ACTION_CANCEL) {
                int s = Math.min(createStartMin, createEndMin);
                int e = Math.max(createStartMin, createEndMin);
                if (e - s < 10) e = Math.min(MINUTES_DAY, s + 30);
                creating = false;
                longPressArmed = false;
                if (action == MotionEvent.ACTION_UP && listener != null) {
                    listener.onCreateRange(s, e);
                }
                invalidate();
                return true;
            }
        }

        boolean handled = gestureDetector.onTouchEvent(event);
        if (action == MotionEvent.ACTION_UP || action == MotionEvent.ACTION_CANCEL) {
            longPressArmed = false;
        }
        return handled || super.onTouchEvent(event);
    }

    @Override
    protected void onDraw(Canvas canvas) {
        super.onDraw(canvas);
        recomputeContent();
        float w = getWidth();
        float h = getHeight();
        float axisX = axisWidth;

        // axis line
        canvas.drawLine(axisX, 0, axisX, h, axisPaint);

        // hours
        for (int hour = 0; hour <= 24; hour++) {
            int min = hour * 60;
            if (hour == 24) min = MINUTES_DAY;
            float y = minutesToY(Math.min(min, MINUTES_DAY - 1));
            if (y < -dp(20) || y > h + dp(20)) continue;
            canvas.drawLine(axisX - dp(6), y, axisX + dp(6), y, axisPaint);
            if (hour < 24) {
                canvas.drawText(String.format(Locale.US, "%02d:00", hour), axisX - dp(10), y + sp(4), hourPaint);
            }
        }

        // now line
        if (isToday()) {
            java.util.Calendar cal = java.util.Calendar.getInstance();
            int nowMin = cal.get(java.util.Calendar.HOUR_OF_DAY) * 60 + cal.get(java.util.Calendar.MINUTE);
            float y = minutesToY(nowMin);
            if (y >= 0 && y <= h) {
                canvas.drawLine(axisX - dp(4), y, w - rightPad, y, nowPaint);
            }
        }

        // draft create
        if (creating) {
            float top = minutesToY(Math.min(createStartMin, createEndMin));
            float bottom = minutesToY(Math.max(createStartMin, createEndMin));
            tmp.set(axisX + leftPad, top, w - rightPad, Math.max(bottom, top + dp(24)));
            canvas.drawRoundRect(tmp, cardRadius, cardRadius, draftPaint);
            canvas.drawText(hm(Math.min(createStartMin, createEndMin)) + " – "
                            + hm(Math.max(createStartMin, createEndMin)),
                    tmp.left + dp(10), tmp.top + dp(18), timePaint);
        }

        // nodes
        float cardLeft = axisX + leftPad;
        float cardRight = w - rightPad;
        for (TimelineNode n : nodes) {
            float top = minutesToY(n.startMinutes);
            float bottom = minutesToY(n.endMinutes);
            float minH = dp(36);
            if (bottom - top < minH) bottom = top + minH;
            if (bottom < -dp(8) || top > h + dp(8)) continue;

            int color = palette[Math.max(0, Math.min(7, n.colorIndex))];
            boolean cancelled = n.isCancelledPlanned();
            boolean reserved = n.isUnfilledPlanned();
            int cardColor = ContextCompat.getColor(getContext(), R.color.ai_surface_elevated);
            if (cancelled) {
                color = ContextCompat.getColor(getContext(), R.color.ai_muted);
            }
            // color bar
            segPaint.setColor(color);
            tmp.set(axisX - dp(3), top, axisX + dp(3), bottom);
            canvas.drawRoundRect(tmp, dp(3), dp(3), segPaint);

            // card
            cardPaint.setStyle(Paint.Style.FILL);
            cardPaint.setColor(cardColor);
            if (cancelled) cardPaint.setAlpha(140);
            else cardPaint.setAlpha(255);
            tmp.set(cardLeft, top, cardRight, bottom);
            canvas.drawRoundRect(tmp, cardRadius, cardRadius, cardPaint);
            if (reserved) {
                Paint stroke = new Paint(Paint.ANTI_ALIAS_FLAG);
                stroke.setStyle(Paint.Style.STROKE);
                stroke.setStrokeWidth(dp(1.5f));
                stroke.setColor(color);
                stroke.setPathEffect(new DashPathEffect(new float[]{dp(5), dp(4)}, 0));
                canvas.drawRoundRect(tmp, cardRadius, cardRadius, stroke);
            }
            // left accent
            segPaint.setColor(color);
            canvas.drawRoundRect(new RectF(cardLeft, top, cardLeft + dp(4), bottom), cardRadius, cardRadius, segPaint);

            float textX = cardLeft + dp(12);
            float textTop = top + dp(16);
            canvas.drawText(n.timeStart + "–" + n.timeEnd, textX, textTop, timePaint);

            String preview = n.displayPreview();
            // single-line ellipsize by measure
            float maxW = cardRight - textX - dp(8);
            String shown = ellipsize(preview, textPaint, maxW);
            canvas.drawText(shown, textX, textTop + dp(18), textPaint);

            if (n.mediaCount > 0) {
                canvas.drawText("📷" + n.mediaCount, cardRight - dp(36), textTop, timePaint);
            }
        }
    }

    private boolean isToday() {
        if (focusDate == null || focusDate.isEmpty()) return true;
        java.text.SimpleDateFormat fmt = new java.text.SimpleDateFormat("yyyy-MM-dd", Locale.US);
        return focusDate.equals(fmt.format(new java.util.Date()));
    }

    private static String ellipsize(String text, Paint paint, float maxW) {
        if (text == null) return "";
        if (paint.measureText(text) <= maxW) return text;
        String ell = "…";
        int lo = 0, hi = text.length();
        while (lo < hi) {
            int mid = (lo + hi + 1) / 2;
            if (paint.measureText(text.substring(0, mid) + ell) <= maxW) lo = mid;
            else hi = mid - 1;
        }
        return lo <= 0 ? ell : text.substring(0, lo) + ell;
    }
}
