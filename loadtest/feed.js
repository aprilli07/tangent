// Load test for the start screen's feed, signed out (PLAN 3.5: < 30 ms).
//
//   docker run --rm -i -e API=http://host.docker.internal:8080 grafana/k6 run - < loadtest/feed.js

import http from "k6/http";
import { check } from "k6";

const API = __ENV.API || "http://localhost:8080";

export const options = {
  scenarios: {
    feed: {
      executor: "constant-arrival-rate",
      rate: Number(__ENV.RATE || 100), // requests per second
      timeUnit: "1s",
      duration: __ENV.DURATION || "30s",
      preAllocatedVUs: 20,
      maxVUs: 200,
    },
  },
  thresholds: {
    http_req_duration: ["p(95)<30"],
    checks: ["rate>0.99"],
  },
  summaryTrendStats: ["avg", "med", "p(90)", "p(95)", "p(99)", "max"],
};

export default function () {
  const res = http.get(`${API}/api/feed`);
  check(res, { "200 with 10 trails": (r) => r.status === 200 && r.json("trails").length === 10 });
}
