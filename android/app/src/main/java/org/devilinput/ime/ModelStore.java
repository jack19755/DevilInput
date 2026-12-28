// SPDX-License-Identifier: GPL-3.0-or-later
package org.devilinput.ime;

import android.content.Context;
import android.content.res.AssetManager;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.HashSet;

/** Install immutable weights only, never editor data. Called off the UI thread. */
final class ModelStore {
    static synchronized String prepare(Context app) throws IOException {
        AssetManager assets = app.getAssets();
        File root = new File(app.getNoBackupFilesDir(), "models");
        if (!root.isDirectory() && !root.mkdirs()) throw new IOException("Model storage");
        HashSet<String> files = new HashSet<>();
        byte[] buffer = new byte[128 * 1024];
        try (BufferedReader reader = new BufferedReader(new InputStreamReader(
                assets.open("models.sha256"), StandardCharsets.US_ASCII))) {
            String line;
            while ((line = reader.readLine()) != null) {
                if (!line.matches("[0-9a-f]{64}  [a-z_]+[.][a-z]+")) throw new IOException("Model manifest");
                String name = line.substring(66);
                if (!files.add(name)) throw new IOException("Duplicate model");
                // Original JSON, text and SQLite resources are part of the APK.
                // The runtime only needs their compiled representations on disk.
                if (!name.endsWith(".nn") && !name.endsWith(".bin")) continue;
                String expected = line.substring(0, 64);
                File target = new File(root, name);
                if (target.isFile() && digest(new FileInputStream(target), null, buffer).equals(expected)) continue;
                File temporary = new File(root, name + ".part");
                try {
                    try (FileOutputStream out = new FileOutputStream(temporary)) {
                        if (!digest(assets.open("models/" + name), out, buffer).equals(expected))
                            throw new IOException("Corrupt packaged weights");
                    }
                    if (!temporary.renameTo(target)) throw new IOException("Model installation");
                } finally {
                    if (temporary.exists()) temporary.delete();
                }
            }
        }
        if (files.size() != 23) throw new IOException("Incomplete models");
        return root.getAbsolutePath();
    }

    private static String digest(InputStream stream, OutputStream out, byte[] buffer) throws IOException {
        try (InputStream in = stream) {
            MessageDigest hash = MessageDigest.getInstance("SHA-256");
            int size;
            while ((size = in.read(buffer)) != -1) {
                hash.update(buffer, 0, size);
                if (out != null) out.write(buffer, 0, size);
            }
            StringBuilder result = new StringBuilder(64);
            for (byte b : hash.digest()) result.append(Integer.toHexString((b & 255) + 256).substring(1));
            return result.toString();
        } catch (NoSuchAlgorithmException impossible) {
            throw new AssertionError(impossible);
        }
    }
}
