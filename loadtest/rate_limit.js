import http from 'k6/http';
import { check } from 'k6';
import { Counter, Rate } from 'k6/metrics';

const allowedRequests = new Counter('allowed_requests');
const rejectedRequests = new Counter('rejected_requests');
const unexpectedResponses = new Rate('unexpected_response_rate');

const baseUrl = __ENV.BASE_URL || 'http://127.0.0.1:8080';
const apiKey = __ENV.API_KEY;

if (!apiKey) {
  throw new Error('API_KEY must be set to a disposable load-test key.');
}

http.setResponseCallback(http.expectedStatuses(200, 429));

export const options = {
  vus: Number(__ENV.VUS || 10),
  duration: __ENV.DURATION || '5s',
  summaryTrendStats: ['avg', 'min', 'med', 'max', 'p(90)', 'p(95)', 'p(99)'],
  thresholds: {
    unexpected_response_rate: ['rate==0'],
  },
};

export default function () {
  const response = http.get(`${baseUrl}/api/data`, {
    headers: { 'X-API-Key': apiKey },
    tags: { name: 'GET /api/data' },
  });
  const expected = response.status === 200 || response.status === 429;

  if (response.status === 200) {
    allowedRequests.add(1);
  } else if (response.status === 429) {
    rejectedRequests.add(1);
  }
  unexpectedResponses.add(!expected);
  check(response, {
    'response is allowed or rate-limited': () => expected,
  });
}
