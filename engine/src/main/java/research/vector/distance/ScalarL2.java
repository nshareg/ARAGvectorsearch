package research.vector.distance;

import java.util.Objects;
import research.vector.storage.HeapFloatStorage;

/** float subtraction, multiplication, then left-to-right float summation; no FMA or sqrt. */
public final class ScalarL2 implements DistanceComputer {
    private final HeapFloatStorage storage;

    public ScalarL2(HeapFloatStorage storage) {
        this.storage = Objects.requireNonNull(storage);
    }

    @Override
    public QueryDistances prepare(float[] query) {
        storage.validate(query);
        // borrowed only for this synchronous query; no stored-vector copies or per-score preparation.
        return new QueryDistances() {
            @Override
            public float score(int id) {
                storage.checkId(id);
                int dimensions = storage.dimensions();
                return squared(query, 0, storage.values, id * dimensions, dimensions);
            }

            @Override
            public void scoreBatch(
                    int[] ids, int offset, int count, float[] output, int outputOffset) {
                storage.checkAccess();
                QueryDistances.super.scoreBatch(ids, offset, count, output, outputOffset);
            }

            @Override
            public float scoreVector(float[] vector) {
                storage.validate(vector);
                return squared(query, 0, vector, 0, storage.dimensions());
            }

            @Override
            public float[] residual(float[] centroid) {
                storage.validate(centroid);
                return computeResidual(query, centroid, storage.dimensions());
            }
        };
    }

    private static float[] computeResidual(float[] query, float[] centroid, int dimensions) {
        float[] residual = new float[dimensions];
        for (int d = 0; d < residual.length; d++) {
            residual[d] = query[d] - centroid[d];
            if (!Float.isFinite(residual[d])) {
                throw new ArithmeticException("Non-finite query residual");
            }
        }
        return residual;
    }

    @Override
    public float between(int leftId, int rightId) {
        storage.checkId(leftId);
        storage.checkId(rightId);
        int dimensions = storage.dimensions();
        return squared(storage.values, leftId * dimensions, storage.values, rightId * dimensions, dimensions);
    }

    public static float squared(float[] left, int a, float[] right, int b, int dimensions) {
        float sum = 0;
        for (int d = 0; d < dimensions; d++) {
            float delta = left[a + d] - right[b + d];
            sum += delta * delta;
        }
        if (!Float.isFinite(sum)) {
            throw new ArithmeticException("Non-finite squared-L2 distance");
        }
        return sum;
    }
}
