// The lesson in progress, kept in this browser so a reload does not throw away
// a lesson that took a minute to write.
import type { MultiChapterStory, Story } from '@/API/StoryModeAPI';

const KEY = 'nq.lesson.v1';

export interface TaskWork {
  query: string;
  solved: boolean;
  // Whether the hint and the reference query are open for this task.
  hint: boolean;
  reference: boolean;
}

export interface SavedLesson {
  story: Story | MultiChapterStory;
  work: Record<string, TaskWork>;
  position: number;
}

const hasSteps = (value: unknown) =>
  Array.isArray(value) && value.every((step) => typeof step?.task === 'string' && typeof step?.solution === 'string');

function isStory(value: unknown): value is Story | MultiChapterStory {
  const story = value as Partial<Story & MultiChapterStory> | null;
  if (!story || typeof story.title !== 'string') {
    return false;
  }
  return Array.isArray(story.chapters)
    ? story.chapters.length > 0 && story.chapters.every((chapter) => hasSteps(chapter?.steps))
    : hasSteps(story.steps) && (story.steps?.length ?? 0) > 0;
}

export function loadSavedLesson(): SavedLesson | null {
  try {
    const saved = JSON.parse(localStorage.getItem(KEY) ?? 'null');
    if (!isStory(saved?.story)) {
      return null;
    }
    return {
      story: saved.story,
      work: typeof saved.work === 'object' && saved.work ? saved.work : {},
      position: Number.isInteger(saved.position) && saved.position >= 0 ? saved.position : 0,
    };
  } catch {
    return null;
  }
}

export function saveLesson(lesson: SavedLesson): void {
  try {
    localStorage.setItem(KEY, JSON.stringify(lesson));
  } catch {
    // Storage full or blocked: the lesson still works, it just will not survive a reload.
  }
}

export function clearSavedLesson(): void {
  try {
    localStorage.removeItem(KEY);
  } catch {
    // Nothing to clear.
  }
}
