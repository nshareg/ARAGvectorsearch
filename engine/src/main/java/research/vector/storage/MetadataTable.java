package research.vector.storage;

import java.util.Objects;

public final class MetadataTable {
    private static final long ROW_PAYLOAD_BYTES = 4L * Integer.BYTES;

    private final int[] category;
    private final int[] tenant;
    private final int[] year;
    private final int[] filterRank;
    private int size;

    public MetadataTable(int capacity) {
        category = new int[capacity];
        tenant = new int[capacity];
        year = new int[capacity];
        filterRank = new int[capacity];
    }

    public void append(Metadata metadata) {
        category[size] = metadata.category();
        tenant[size] = metadata.tenant();
        year[size] = metadata.year();
        filterRank[size] = metadata.filterRank();
        size++;
    }

    public int category(int id) {
        return category[Objects.checkIndex(id, size)];
    }

    public int tenant(int id) {
        return tenant[Objects.checkIndex(id, size)];
    }

    public int year(int id) {
        return year[Objects.checkIndex(id, size)];
    }

    public int filterRank(int id) {
        return filterRank[Objects.checkIndex(id, size)];
    }

    public int size() {
        return size;
    }

    public long allocatedPayloadBytes() {
        return ROW_PAYLOAD_BYTES * category.length;
    }

    public long logicalPayloadBytes() {
        return ROW_PAYLOAD_BYTES * size;
    }
}
