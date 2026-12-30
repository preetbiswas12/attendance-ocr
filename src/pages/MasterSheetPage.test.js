import React from 'react';
import { render, screen, fireEvent, waitFor, within } from '@testing-library/react';
import axios from 'axios';
import MasterSheetPage, { matchPresent } from './MasterSheetPage';
import { recognizeSheet } from '../ocr';

jest.mock('axios');
jest.mock('../ocr', () => ({
  recognizeSheet: jest.fn(),
  isPdfFile: jest.fn(() => false),
  pdfToPageFiles: jest.fn(),
}));

// Rendering the full page repeatedly is slow on CI runners.
jest.setTimeout(30000);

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
    expect(res.matchedNames).toEqual(['Amit Kumar']);
  });

  test('matches single-word handwritten name and numbered OCR lines to roster', () => {
    const res = matchPresent(
      [
        { name: 'Amit', present: true },
        { name: '2. Sara Singh', present: true },
      ],
      roster
    );
    expect(res.added).toHaveLength(0);
    expect(res.present.s1).toBe(true);
    expect(res.present.s2).toBe(true);
    expect(res.matchedNames).toEqual(
      expect.arrayContaining(['Amit Kumar', 'Sara Singh'])
    );
  });
});

test('validates session From/To times before saving setup', () => {
  render(<MasterSheetPage />);

  fireEvent.change(screen.getByPlaceholderText('e.g. 5-Day Seminar'), {
    target: { value: 'Workshop' },
  });
  fireEvent.change(screen.getByPlaceholderText('Add a student name'), {
    target: { value: 'Amit Kumar' },
  });
  fireEvent.click(screen.getByText('Add Student'));
  fireEvent.click(screen.getByText('Add Session'));
  fireEvent.change(screen.getByPlaceholderText('e.g. Morning session'), {
    target: { value: 'Afternoon' },
  });
  fireEvent.click(screen.getByText('Create Session & Continue'));

  expect(
    screen.getByText(/session 1 needs both a valid From and To time/i)
  ).toBeInTheDocument();

  fireEvent.change(screen.getByLabelText(/session 1 from/), {
    target: { value: '15:00' },
  });
  fireEvent.change(screen.getByLabelText(/session 1 to/), {
    target: { value: '13:00' },
  });
  fireEvent.click(screen.getByText('Create Session & Continue'));

  expect(
    screen.getByText(/has From time after To time/i)
  ).toBeInTheDocument();
});

test('splits a day into timed sessions and saves attendance separately per session', async () => {
  recognizeSheet.mockResolvedValue([
    { text: 'Amit Kumar', box: [1, 1, 2, 2], conf: 0.9 },
  ]);
  axios.post.mockResolvedValue({
    data: {
      status: 'success',
      students: [{ name: 'Amit Kumar', present: true }],
      overlay: '',
    },
  });

  const { container } = render(<MasterSheetPage />);

  fireEvent.change(screen.getByPlaceholderText('e.g. 5-Day Seminar'), {
    target: { value: 'Workshop' },
  });
  fireEvent.change(container.querySelector('input[name="numDays"]'), {
    target: { value: '2' },
  });
  fireEvent.change(screen.getByPlaceholderText('Add a student name'), {
    target: { value: 'Amit Kumar' },
  });
  fireEvent.click(screen.getByText('Add Student'));

  // Same two sessions apply to every day by default.
  expect(screen.getByRole('checkbox')).toBeChecked();
  fireEvent.click(screen.getByText('Add Session'));
  fireEvent.change(screen.getByLabelText('all session 1 name'), {
    target: { value: 'Morning' },
  });
  fireEvent.change(screen.getByLabelText('all session 1 from'), {
    target: { value: '09:00' },
  });
  fireEvent.change(screen.getByLabelText('all session 1 to'), {
    target: { value: '11:00' },
  });
  fireEvent.click(screen.getByText('Add Session'));
  fireEvent.change(screen.getByLabelText('all session 2 name'), {
    target: { value: 'Afternoon' },
  });
  fireEvent.change(screen.getByLabelText('all session 2 from'), {
    target: { value: '13:00' },
  });
  fireEvent.change(screen.getByLabelText('all session 2 to'), {
    target: { value: '15:00' },
  });
  fireEvent.click(screen.getByText('Create Session & Continue'));

  const sessionSelect = screen.getByLabelText('Session');
  expect(
    screen.getByRole('option', { name: /Morning \(09:00–11:00\)/ })
  ).toBeInTheDocument();
  expect(
    screen.getByRole('option', { name: /Afternoon \(13:00–15:00\)/ })
  ).toBeInTheDocument();

  // Mark the Morning session for day 1.
  const file = new File(['fake'], 'morning.png', { type: 'image/png' });
  fireEvent.change(
    container.querySelector('.master-day-form input[type="file"]'),
    { target: { files: [file] } }
  );
  fireEvent.click(screen.getByRole('button', { name: /Upload & Match for/ }));
  await waitFor(() =>
    expect(screen.getByText(/Detected 1 signature/)).toBeInTheDocument()
  );
  fireEvent.click(screen.getByText('Save Day Attendance'));
  expect(screen.getByText(/Saved attendance for/)).toBeInTheDocument();
  expect(
    screen.getByRole('option', { name: /1\/2 sessions saved/ })
  ).toBeInTheDocument();

  // Switch to the Afternoon session — it is still unmarked.
  fireEvent.change(sessionSelect, {
    target: {
      value: screen.getByRole('option', {
        name: /Afternoon \(13:00–15:00\)/,
      }).value,
    },
  });
  expect(
    screen.getByText(/No attendance recorded for .* Afternoon \(13:00–15:00\)/i)
  ).toBeInTheDocument();

  // The Master Sheet has one column per day + session (same sessions on
  // both days, so each session header repeats for each date).
  fireEvent.click(screen.getByText('3. Master Sheet'));
  expect(screen.getAllByText('Morning · 09:00–11:00')).toHaveLength(2);
  expect(screen.getAllByText('Afternoon · 13:00–15:00')).toHaveLength(2);
  const amitRow = screen.getByText('Amit Kumar').closest('tr');
  expect(within(amitRow).getByText('P')).toBeInTheDocument();
  expect(within(amitRow).getAllByText('—')).toHaveLength(3);
  expect(within(amitRow).getByText('1 / 1')).toBeInTheDocument();
});

test('parses an uploaded Excel schedule with AI and fills dates, sessions and roster', async () => {
  axios.post.mockResolvedValue({
    data: {
      status: 'success',
      source: 'ai',
      title: 'AI Timetable',
      schedule: {
        '2026-01-05': [
          { name: 'Morning', from: '09:00', to: '11:00' },
          { name: 'Evening', from: '16:00', to: '18:00' },
        ],
        '2026-01-06': [{ name: 'Lab', from: '10:00', to: '12:00' }],
      },
      templateSessions: [],
      roster: ['Amit Kumar', 'Sara Singh'],
      warnings: [],
    },
  });

  const { container } = render(<MasterSheetPage />);
  fireEvent.change(container.querySelector('input[name="startDate"]'), {
    target: { value: '2026-01-05' },
  });
  const scheduleFile = new File(['fake xlsx'], 'timetable.xlsx', {
    type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
  });
  fireEvent.change(screen.getByLabelText('Schedule Excel or CSV file'), {
    target: { files: [scheduleFile] },
  });
  fireEvent.click(screen.getByText('Parse Schedule with AI'));

  await waitFor(() =>
    expect(
      screen.getByText(/Parsed 3 session\(s\) across 2 day\(s\) with AI/i)
    ).toBeInTheDocument()
  );
  expect(axios.post).toHaveBeenCalledWith(
    expect.stringContaining('/parse-schedule'),
    expect.any(FormData),
    expect.anything()
  );
  expect(container.querySelector('input[name="startDate"]').value).toBe(
    '2026-01-05'
  );
  expect(container.querySelector('input[name="numDays"]').value).toBe('2');
  expect(
    screen.getAllByLabelText(/Student \d+ name/).map((el) => el.value)
  ).toEqual(['Amit Kumar', 'Sara Singh']);
  // Day 1 and day 2 differ, so the editor switches to per-day sessions.
  expect(screen.getByRole('checkbox')).not.toBeChecked();
  expect(
    screen.getAllByPlaceholderText('e.g. Morning session').map((el) => el.value)
  ).toEqual(['Morning', 'Evening', 'Lab']);
  expect(
    screen.getAllByLabelText(/session 1 from/).map((el) => el.value)
  ).toEqual(['09:00', '10:00']);

  fireEvent.click(screen.getByText('Create Session & Continue'));
  expect(screen.getByRole('option', { name: /Morning \(09:00–11:00\)/ })).toBeInTheDocument();
  expect(screen.getByRole('option', { name: /Evening \(16:00–18:00\)/ })).toBeInTheDocument();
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
