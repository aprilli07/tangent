package dev.tangent.api.concept;

import com.fasterxml.jackson.annotation.JsonUnwrapped;

/** @param otherName the name that matched, if it wasn't the title: "WW2" for World War II */
public record SearchResult(@JsonUnwrapped Concept concept, String otherName) {
}
