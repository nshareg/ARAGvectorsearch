package research.vector.storage;

import java.util.Objects;

public final class VectorTable {
    private static final int BITS_PER_WORD = Long.SIZE;
    private static final int WORD_INDEX_SHIFT = 6;
    private static final int BIT_INDEX_MASK = BITS_PER_WORD - 1;
    private static final int TOMBSTONE_ARRAY_HEADER_BYTES = 16;

    private final HeapFloatStorage storage;
    private final MetadataTable metadata;
    private final long[] tombstones;
    private int liveSize;

    public VectorTable(int capacity, int dimensions) {
        this(capacity, dimensions, true);
    }

    public VectorTable(int capacity, int dimensions, boolean deletionSupported) {
        storage = new HeapFloatStorage(capacity, dimensions);
        try {
            metadata = new MetadataTable(capacity);
            tombstones = deletionSupported
                    ? new long[(int) (((long) capacity + BIT_INDEX_MASK) / BITS_PER_WORD)]
                    : null;
        } catch (RuntimeException | Error failure) {
            storage.close();
            throw failure;
        }
    }

    public int append(float[] vector, Metadata row) {
        storage.checkAccess();
        Objects.requireNonNull(row, "metadata");
        int id = storage.append(vector);
        metadata.append(row);
        liveSize++;
        return id;
    }

    // only VectorEngine calls this mutation boundary. Coordinates/metadata/graph remain untouched.
    public boolean delete(int id) {
        storage.checkId(id);
        if (tombstones == null) {
            throw new UnsupportedOperationException("Deletion is unsupported");
        }
        int word = id >>> WORD_INDEX_SHIFT;
        long bit = 1L << (id & BIT_INDEX_MASK);
        if ((tombstones[word] & bit) != 0) {
            return false;
        }
        tombstones[word] |= bit;
        liveSize--;
        return true;
    }

    public boolean isLive(int id) {
        storage.checkId(id);
        return tombstones == null
                || (tombstones[id >>> WORD_INDEX_SHIFT] & (1L << (id & BIT_INDEX_MASK))) == 0;
    }

    public int liveSize() {
        checkAccess();
        return liveSize;
    }

    /** fixed bit payload; deletion frees no allocation. Array header is estimated separately. */
    public long tombstonePayloadBytes() {
        return tombstones == null ? 0 : (long) tombstones.length * Long.BYTES;
    }

    public long tombstoneEstimatedBytes() {
        return tombstones == null ? 0 : tombstonePayloadBytes() + TOMBSTONE_ARRAY_HEADER_BYTES;
    }

    public VectorStorage storage() {
        return storage;
    }

    public HeapFloatStorage heapStorage() {
        return storage;
    }

    public void checkAccess() {
        storage.checkAccess();
    }

    public void close() {
        storage.close();
    }

    public MetadataTable metadata() {
        return metadata;
    }

    public int size() {
        return storage.size();
    }
}
