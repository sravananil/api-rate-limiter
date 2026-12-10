import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { vi, test, expect } from 'vitest';
import App from './App';

vi.mock('./services/api', () => ({
  api: {
    health: vi.fn().mockResolvedValue({
      status: 'healthy',
      redis: 'healthy',
      database: 'healthy',
      backend: 'healthy',
    }),
    tiers: vi.fn().mockResolvedValue([
      { tier_name: 'free', requests_limit: 10, window_seconds: 60, description: 'Free' },
    ]),
    createKey: vi.fn().mockResolvedValue({
      id: 7,
      raw_key: 'rl_test_once',
      warning: 'shown once',
      tier: 'free',
      is_active: true,
    }),
    revokeKey: vi.fn().mockResolvedValue({ id: 7, revoked: true }),
    rotateKey: vi.fn().mockResolvedValue({
      id: 8,
      revoked_key_id: 7,
      raw_key: 'rl_rotated_once',
      tier: 'free',
      is_active: true,
    }),
  },
}));

test('renders the dashboard and system health', async () => {
  render(<App />);
  expect(screen.getByText('RateGuard')).toBeInTheDocument();
  await waitFor(() => expect(screen.getByText('System healthy')).toBeInTheDocument());
});

test('shows loading error guidance when no API key is configured', () => {
  render(<App />);
  expect(screen.getAllByText(/Configure an API key/i).length).toBeGreaterThan(0);
});

test('shows loading and empty states for API key management', () => {
  render(<App />);
  expect(screen.getByText('Connect with an API key to list keys.')).toBeInTheDocument();
  expect(screen.getByText('No violations recorded.')).toBeInTheDocument();
});

test('can submit API key creation and show raw key once', async () => {
  render(<App />);
  fireEvent.change(screen.getByPlaceholderText('Optional'), {
    target: { value: 'test-admin-token' },
  });
  fireEvent.change(screen.getByPlaceholderText('Owner ID'), {
    target: { value: 'owner-a' },
  });
  fireEvent.click(screen.getByText('Create key'));
  expect(await screen.findByText(/New raw key/)).toBeInTheDocument();
  expect(screen.getByText('rl_test_once')).toBeInTheDocument();
});
