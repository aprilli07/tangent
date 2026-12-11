package dev.tangent.api.trail;

/** Shared so the Postgres and in-memory paths produce bit-identical vectors, and so identical trails. */
public final class VectorMath {

	private VectorMath() {
	}

	/** Scales {@code v} to unit length in place (no-op for the zero vector) and returns it. */
	public static float[] normalizeInPlace(float[] v) {
		double norm = 0;
		for (float x : v) {
			norm += x * x;
		}
		norm = Math.sqrt(norm);
		if (norm > 0) {
			for (int i = 0; i < v.length; i++) {
				v[i] = (float) (v[i] / norm);
			}
		}
		return v;
	}
}
