package research.vector.distance;

import java.util.Objects;

@FunctionalInterface
public interface QueryDistances {
    float score(int id);

    /**
     * scores a borrowed, read-only external vector, such as an IVF centroid, against the prepared query.
     * implementations must not retain or modify it. ID-only scorers need not implement this extension.
     */
    default float scoreVector(float[] vector) {
        throw new UnsupportedOperationException(
                "This prepared scorer does not support external vectors");
    }

    /**
     * returns a new caller-owned float32 query-minus-centroid residual for IVF-PQ table preparation.
     * the borrowed centroid must not be modified or retained; non-finite subtraction must be rejected.
     * ID-only scorers remain compatible and need not implement this extension.
     */
    default float[] residual(float[] centroid) {
        throw new UnsupportedOperationException(
                "This prepared scorer does not support query residuals");
    }

    default void scoreBatch(int[] ids, int offset, int count, float[] output, int outputOffset) {
        Objects.checkFromIndexSize(offset, count, ids.length);
        Objects.checkFromIndexSize(outputOffset, count, output.length);
        for (int i = 0; i < count; i++) {
            output[outputOffset + i] = score(ids[offset + i]);
        }
    }
}
