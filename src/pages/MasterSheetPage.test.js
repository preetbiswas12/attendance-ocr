import React from 'react';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import axios from 'axios';
import MasterSheetPage, { matchPresent } from './MasterSheetPage';
import { recognizeSheet } from '../ocr';

jest.mock('axios');
jest.mock('../ocr', () => ({
  recognizeSheet: jest.fn(),
}));

beforeEach(() => {
  window.localStorage.clear();
  jest.clearAllMocks();
  axios.put.mockResolvedValue({ data: { status: 'success' } });
  axios.delete.mockResolvedValue({ data: { status: 'success' } });
});

test('creates a session from a manual roster and opens the master sheet', () => {
  render(<MasterSheetPage />);

  fireEvent.change(screen.getByPlaceholderText('e.g. 5-Day Seminar'), {
    target: { value: 'Seminar' },
  });
  fireEvent.change(screen.getByPlaceholderText('Add a student name'), {
    target: { value: 'Amit Kumar' },
  });
  fireEvent.click(screen.getByText('Add Student'));
  expect(screen.getByDisplayValue('Amit Kumar')).toBeInTheDocument();

  fireEvent.click(screen.getByText('Create Session & Continue'));
  expect(screen.getByText(/Upload & Match for/)).toBeInTheDocument();

  fireEvent.click(screen.getByText('3. Master Sheet'));
  expect(screen.getByText('Amit Kumar')).toBeInTheDocument();
  expect(
    screen.getByText(/No days have been marked yet/i)
  ).toBeInTheDocument();
});

describe('matchPresent', () => {
  const roster = [
    { id: 's1', name: 'Amit Kumar' },
    { id: 's2', name: 'Sara Singh' },
  ];

  test('marks roster matches present and defaults missing students to absent', () => {
    const res = matchPresent(
      [{ name: 'Amit Kumar', present: true }, { name: 'Preet', present: true }],
      roster
    );
    expect(res.present.s1).toBe(true);
    expect(res.present.s2).toBe(false);
    expect(res.matchedCount).toBe(1);
    expect(res.detectedPresentCount).toBe(2);
    expect(res.added).toHaveLength(1);
    expect(res.added[0].name).toBe('Preet');
    expect(res.present[res.added[0].id]).toBe(true);
  });

  test('matches an existing roster student even when the day sheet only has a handwritten name', () => {
    const res = matchPresent(
      [{ name: 'Preet', present: true }],
      [...roster, { id: 's3', name: 'Preet' }]
    );
    expect(res.added).toHaveLength(0);
    expect(res.present.s3).toBe(true);
    expect(res.present.s1).toBe(false);
    expect(res.present.s2).toBe(false);
  });

  test('does not add absent extras and dedupes duplicate present extras', () => {
    const res = matchPresent(
      [
        { name: 'Preet', present: true },
        { name: 'Preet', present: true },
        { name: 'Ghost', present: false },
      ],
      roster
    );
    expect(res.added).toHaveLength(1);
    expect(res.added[0].name).toBe('Preet');
    expect(res.present[res.added[0].id]).toBe(true);
  });

  test('fuzzy matches OCR variants instead of adding duplicates', () => {
    const res = matchPresent(
      [{ name: 'Amit Kumr', present: true }],
      roster
    );
    expect(res.added).toHaveLength(0);
    expect(res.present.s1).toBe(true);
    expect(res.present.s2).toBe(false);
  });
});

test('adds an extra present name to the roster and marks missing roster students absent', async () => {
  recognizeSheet.mockResolvedValue([
    { text: 'Amit Kumar', box: [1, 1, 2, 2], conf: 0.9 },
    { text: 'Preet', box: [1, 1, 2, 2], conf: 0.9 },
  ]);
  axios.post.mockResolvedValue({
    data: {
      status: 'success',
      students: [
        { name: 'Amit Kumar', present: true },
        { name: 'Preet', present: true },
      ],
      overlay: '',
    },
  });

  const { container } = render(<MasterSheetPage />);

  fireEvent.change(screen.getByPlaceholderText('e.g. 5-Day Seminar'), {
    target: { value: 'Seminar' },
  });
  ['Amit Kumar', 'Sara Singh'].forEach((name) => {
    fireEvent.change(screen.getByPlaceholderText('Add a student name'), {
      target: { value: name },
    });
    fireEvent.click(screen.getByText('Add Student'));
  });
  fireEvent.click(screen.getByText('Create Session & Continue'));

  const file = new File(['fake'], 'day.png', { type: 'image/png' });
  const fileInput = container.querySelector('.master-day-form input[type="file"]');
  fireEvent.change(fileInput, { target: { files: [file] } });
  fireEvent.click(screen.getByRole('button', { name: /Upload & Match for/ }));

  await waitFor(() =>
    expect(screen.getByText(/New name\(s\) found present/)).toBeInTheDocument()
  );
  expect(screen.getByText('Preet (new)')).toBeInTheDocument();
  expect(screen.getByText(/Present: 2 \/ 3/)).toBeInTheDocument();

  fireEvent.click(screen.getByText('Save Day Attendance'));
  expect(screen.getByText(/Added 1 new student\(s\) to the roster/)).toBeInTheDocument();

  fireEvent.click(screen.getByText('3. Master Sheet'));
  const preetRow = screen.getByText('Preet').closest('tr');
  const saraRow = screen.getByText('Sara Singh').closest('tr');
  expect(within(preetRow).getByText('P')).toBeInTheDocument();
  expect(within(saraRow).getByText('A')).toBeInTheDocument();
});
