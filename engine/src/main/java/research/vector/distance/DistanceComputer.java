package research.vector.distance;

public interface DistanceComputer {
    QueryDistances prepare(float[] query);

    float between(int leftId, int rightId);
}
