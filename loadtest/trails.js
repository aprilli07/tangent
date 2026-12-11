// Load test for trail generation (PLAN 1.7: p95 < 50 ms).
//
//   docker run --rm -i -e API=http://host.docker.internal:8080 grafana/k6 run - < loadtest/trails.js
//
// A steady arrival rate (not a fixed number of users), so a slow server shows up as latency
// instead of as fewer requests. Seeds are the 50 evaluation topics, picked at random.

import http from "k6/http";
import { check } from "k6";

const API = __ENV.API || "http://localhost:8080";
const RATE = Number(__ENV.RATE || 20); // trails per second
const SEEDS = [
  "Silk Road", "Taylor Swift", "Black hole", "Byzantine Empire", "Jazz",
  "Octopus", "Mitochondria", "Ramen", "Riemann hypothesis", "Sourdough",
  "Ansel Adams", "Bloom filter", "Photosynthesis", "French Revolution", "Chess",
  "Volcano", "Coffee", "Renaissance", "Quantum entanglement", "William Shakespeare",
  "Roman Empire", "Dinosaur", "Bitcoin", "Origami", "Antarctica",
  "Ludwig van Beethoven", "Samurai", "Tea", "Plate tectonics", "Vikings",
  "Impressionism", "Machine learning", "Ancient Egypt", "Western honey bee", "Moon",
  "Mount Everest", "Olympic Games", "Basketball", "Chocolate", "Penicillin",
  "Great Wall of China", "Hip-hop", "Electric vehicle", "Coral reef", "Sushi",
  "Cryptography", "Leonardo da Vinci", "Ottoman Empire", "Tardigrade", "Jupiter",
];

export const options = {
  scenarios: {
    trails: {
      executor: "constant-arrival-rate",
      rate: RATE,
      timeUnit: "1s",
      duration: __ENV.DURATION || "60s",
      preAllocatedVUs: 20,
      maxVUs: 200,
    },
  },
  thresholds: {
    "http_req_duration{name:generate}": ["p(95)<50"],
    checks: ["rate>0.99"],
  },
  summaryTrendStats: ["avg", "med", "p(90)", "p(95)", "p(99)", "max"],
};

export default function () {
  const seed = SEEDS[Math.floor(Math.random() * SEEDS.length)];
  const res = http.post(`${API}/api/trails/generate`, JSON.stringify({ seedTitle: seed, length: 7 }), {
    headers: { "Content-Type": "application/json" },
    tags: { name: "generate" },
  });
  check(res, { "200 with 7 steps": (r) => r.status === 200 && r.json("steps").length === 7 });
}
