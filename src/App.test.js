import { render, screen, waitFor } from '@testing-library/react';
import App from './App';

beforeEach(() => {
  window.localStorage.clear();
  window.history.pushState({}, '', '/');
});

test('opens the workplace dashboard by default with only the Master Sheet tool', async () => {
  render(<App />);
  await waitFor(() =>
    expect(window.location.pathname).toBe('/workplace')
  );
  expect(
    screen.getByRole('heading', { name: 'Master Sheet' })
  ).toBeInTheDocument();
  expect(screen.queryByText(/Mark Attendance/i)).not.toBeInTheDocument();
  expect(screen.queryByText(/Monthly Summarizer/i)).not.toBeInTheDocument();
  expect(screen.queryByText(/AttendIQ/i)).not.toBeInTheDocument();
  expect(
    screen.queryByText(/Revolutionizing Attendance with Intelligence/i)
  ).not.toBeInTheDocument();
});

test.each(['/attendiq', '/monthly-summary', '/mark-attendance', '/Workplace'])(
  'legacy route %s redirects to the workplace dashboard',
  async (path) => {
    window.history.pushState({}, '', path);
    render(<App />);
    await waitFor(() =>
      expect(window.location.pathname).toBe('/workplace')
    );
    expect(
      screen.getByRole('heading', { name: 'Master Sheet' })
    ).toBeInTheDocument();
  }
);
