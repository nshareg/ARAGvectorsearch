package research.vector.search;

import java.util.ArrayList;
import java.util.Arrays;
import java.util.List;
import java.util.NoSuchElementException;

public final class PrimitiveNeighborHeap {
    private static final int INITIAL_CAPACITY = 11;
    private static final int SMALL_GROWTH_THRESHOLD = 64;
    private static final long MAX_ARRAY_LENGTH = Integer.MAX_VALUE - 8L;
    private static final long HEAP_OBJECT_AND_ARRAYS_OVERHEAD_BYTES = 64L;
    private static final long PRIMITIVE_SLOT_BYTES = 8L;

    private final boolean worstFirst;
    private int[] ids = new int[INITIAL_CAPACITY];
    private float[] distances = new float[INITIAL_CAPACITY];
    private int size;

    public PrimitiveNeighborHeap(boolean worstFirst) {
        this.worstFirst = worstFirst;
    }

    public int size() {
        return size;
    }

    public boolean isEmpty() {
        return size == 0;
    }

    public int firstId() {
        checkNotEmpty();
        return ids[0];
    }

    public float firstDistance() {
        checkNotEmpty();
        return distances[0];
    }

    public long estimatedBytes() {
        return HEAP_OBJECT_AND_ARRAYS_OVERHEAD_BYTES + PRIMITIVE_SLOT_BYTES * ids.length;
    }

    public static void validate(int id, float distance) {
        if (id < 0 || !Float.isFinite(distance) || distance < 0) {
            throw new IllegalArgumentException("Invalid neighbor");
        }
    }

    public void add(int id, float distance) {
        validate(id, distance);
        if (size == ids.length) {
            grow();
        }
        int position = size++;
        while (position > 0) {
            int parent = (position - 1) >>> 1;
            if (!before(id, distance, ids[parent], distances[parent])) {
                break;
            }
            ids[position] = ids[parent];
            distances[position] = distances[parent];
            position = parent;
        }
        ids[position] = id;
        distances[position] = distance;
    }

    public void removeFirst() {
        checkNotEmpty();
        int last = --size;
        if (last == 0) {
            return;
        }
        int id = ids[last];
        float distance = distances[last];
        int position = 0;
        int half = size >>> 1;
        while (position < half) {
            int child = (position << 1) + 1;
            int right = child + 1;
            if (right < size
                    && before(ids[right], distances[right], ids[child], distances[child])) {
                child = right;
            }
            if (!before(ids[child], distances[child], id, distance)) {
                break;
            }
            ids[position] = ids[child];
            distances[position] = distances[child];
            position = child;
        }
        ids[position] = id;
        distances[position] = distance;
    }

    public List<Neighbor> neighbors() {
        var result = new ArrayList<Neighbor>(size);
        for (int position = 0; position < size; position++) {
            result.add(new Neighbor(ids[position], distances[position]));
        }
        return result;
    }

    private boolean before(int leftId, float leftDistance, int rightId, float rightDistance) {
        int comparison = Float.compare(leftDistance, rightDistance);
        if (comparison == 0) {
            comparison = Integer.compare(leftId, rightId);
        }
        return worstFirst ? comparison > 0 : comparison < 0;
    }

    private void checkNotEmpty() {
        if (size == 0) {
            throw new NoSuchElementException();
        }
    }

    private void grow() {
        long increment = ids.length < SMALL_GROWTH_THRESHOLD
                ? ids.length + 2L
                : ids.length / 2L;
        long proposed = (long) ids.length + increment;
        int capacity = (int) Math.min(MAX_ARRAY_LENGTH, proposed);
        if (capacity <= size) {
            throw new OutOfMemoryError("Candidate heap capacity exhausted");
        }
        ids = Arrays.copyOf(ids, capacity);
        distances = Arrays.copyOf(distances, capacity);
    }
}
