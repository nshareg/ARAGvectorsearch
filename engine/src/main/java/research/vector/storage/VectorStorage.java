package research.vector.storage;

/** read-only view of engine-owned vectors. */
public interface VectorStorage {
    int size();

    int capacity();

    int dimensions();

    float coordinate(int id, int dimension);

    long logicalPayloadBytes();

    long allocatedPayloadBytes();
}
