// SPDX-License-Identifier: GPL-3.0-or-later
package org.devilinput.ime;

final class NativeDecoder implements AutoCloseable {
    static { System.loadLibrary("devil"); }
    private long handle;
    NativeDecoder(String folder) { handle = open(folder); }
    Conversion query(String raw, String locked, String history, int limit) {
        return new Conversion(raw, lookup(handle, raw, locked, history, limit));
    }
    void reset() { if (handle != 0) forget(handle); }
    @Override public void close() {
        release(handle);
        handle = 0;
    }
    private static native long open(String directory);
    private static native String[] lookup(long handle, String raw, String locked, String history, int limit);
    private static native void forget(long handle);
    private static native void release(long handle);
}
