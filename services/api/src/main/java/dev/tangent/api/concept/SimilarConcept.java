package dev.tangent.api.concept;

/** A concept close in meaning to another; similarity is cosine similarity of summary embeddings (1 = same). */
public record SimilarConcept(long id, String title, String summary, String thumbnailUrl, double similarity) {
}
