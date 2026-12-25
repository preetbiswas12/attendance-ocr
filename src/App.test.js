import { render, screen } from '@testing-library/react';
import App from './App';

test('renders the welcome page', () => {
  render(<App />);
  expect(
    screen.getByText(/Revolutionizing Attendance with Intelligence/i)
  ).toBeInTheDocument();
});
