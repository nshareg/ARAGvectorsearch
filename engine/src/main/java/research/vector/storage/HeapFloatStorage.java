package research.vector.storage;

import java.util.Objects;

/** one fixed-capacity, row-major float array. Mutation is package-private. */
public final class HeapFloatStorage implements VectorStorage {
    private static final long MAX_ARRAY_LENGTH = Integer.MAX_VALUE - 8L;

    private final int capacity;
    private final int dimensions;
    public final float[] values;
    private int size;
    private boolean closed;

    public HeapFloatStorage(int capacity, int dimensions) {
        if (capacity < 0 || dimensions <= 0) {
            throw new IllegalArgumentException("capacity >= 0 and dimensions > 0 required");
        }
        long elements = (long) capacity * dimensions;
        if (elements > MAX_ARRAY_LENGTH) {
            throw new IllegalArgumentException("capacity * dimensions exceeds Java array limit");
        }
        this.capacity = capacity;
        this.dimensions = dimensions;
        values = new float[(int) elements];
    }

    public void validate(float[] vector) {
        checkAccess();
        Objects.requireNonNull(vector, "vector");
        if (vector.length != dimensions) {
            throw new IllegalArgumentException("Vector dimension mismatch");
        }
        for (float value : vector) {
            if (!Float.isFinite(value)) {
                throw new IllegalArgumentException("Vector contains non-finite value");
            }
        }
    }

    int append(float[] vector) {
        validate(vector);
        if (size == capacity) {
            throw new IllegalStateException("Vector capacity exceeded: " + capacity);
        }
        System.arraycopy(vector, 0, values, size * dimensions, dimensions);
        return size++;
    }

    public void checkId(int id) {
        checkAccess();
        Objects.checkIndex(id, size);
    }

    @Override
    public float coordinate(int id, int dimension) {
        checkId(id);
        Objects.checkIndex(dimension, dimensions);
        return values[id * dimensions + dimension];
    }

    @Override
    public int size() {
        checkAccess();
        return size;
    }

    @Override
    public int capacity() {
        return capacity;
    }

    @Override
    public int dimensions() {
        return dimensions;
    }

    @Override
    public long logicalPayloadBytes() {
        checkAccess();
        return (long) size * dimensions * Float.BYTES;
    }

    @Override
    public long allocatedPayloadBytes() {
        return (long) values.length * Float.BYTES;
    }

    public void checkAccess() {
        if (closed) {
            throw new IllegalStateException("Storage is closed");
        }
    }

    public void close() {
        closed = true;
    }
}
