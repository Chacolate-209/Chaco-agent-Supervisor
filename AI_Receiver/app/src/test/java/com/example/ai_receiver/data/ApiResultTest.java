package com.example.ai_receiver.data;

import static org.junit.Assert.assertEquals;
import static org.junit.Assert.assertFalse;
import static org.junit.Assert.assertTrue;

import org.junit.Test;

public class ApiResultTest {
    @Test
    public void successKeepsDecodedData() {
        ApiResult<String> result = ApiResult.success("timeline");
        assertTrue(result.isSuccess());
        assertEquals("timeline", result.getData());
    }

    @Test
    public void failureDoesNotExposeData() {
        ApiResult<String> result = ApiResult.failure("network failed", 503, null);
        assertFalse(result.isSuccess());
        assertEquals("network failed", result.getErrorMessage());
        assertEquals(503, result.getStatusCode());
    }
}
