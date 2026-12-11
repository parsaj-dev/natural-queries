// What a visitor can choose on the Learn page, and one shape for the two kinds
// of lesson the API returns, so the page draws both the same way.
import type { Difficulty, MultiChapterStory, Story, StoryStep } from '@/API/StoryModeAPI';

export interface LessonOption {
  value: string;
  label: string;
  detail: string;
}

// Values are the ones POST /story accepts (app/story/prompts.py).
export const DATA_OPTIONS: LessonOption[] = [
  { value: 'well_locations', label: 'Well locations', detail: 'Coordinates, elevation and the survey grid' },
  { value: 'drilling_info', label: 'Drilling and construction', detail: 'Methods, depths, drillers and logged geology' },
  { value: 'chemical_analysis', label: 'Water samples', detail: 'Lab analyses, one reading per element' },
  { value: 'water_quality', label: 'Water quality limits', detail: 'Readings against thresholds such as iron' },
  { value: 'well_ownership', label: 'Well owners', detail: 'Who owns each well' },
];

export const SKILL_OPTIONS: LessonOption[] = [
  { value: 'basic_select', label: 'Select and filter', detail: 'SELECT, WHERE, ORDER BY' },
  { value: 'joins', label: 'Joins', detail: 'Following keys from one table to another' },
  { value: 'aggregates', label: 'Grouping', detail: 'GROUP BY, COUNT, AVG, HAVING' },
  { value: 'complex_conditions', label: 'Conditions', detail: 'CASE, ranges, AND and OR together' },
  { value: 'temporal_analysis', label: 'Dates', detail: 'Years, decades and date ranges' },
];

export const DIFFICULTIES: { value: Difficulty; label: string }[] = [
  { value: 'beginner', label: 'Beginner' },
  { value: 'intermediate', label: 'Intermediate' },
  { value: 'advanced', label: 'Advanced' },
];

// The skills a random pick draws from at each level, and how many it takes.
const SKILL_POOL: Record<Difficulty, { from: string[]; take: number }> = {
  beginner: { from: ['basic_select', 'joins'], take: 1 },
  intermediate: { from: ['joins', 'aggregates', 'temporal_analysis'], take: 2 },
  advanced: { from: ['joins', 'aggregates', 'complex_conditions', 'temporal_analysis'], take: 3 },
};

const DATA_TAKE: Record<Difficulty, number> = { beginner: 1, intermediate: 2, advanced: 2 };

function sample(values: string[], count: number, random: () => number): string[] {
  const pool = [...values];
  const picked: string[] = [];
  while (picked.length < count && pool.length > 0) {
    picked.push(pool.splice(Math.floor(random() * pool.length), 1)[0]);
  }
  return picked;
}

// "Pick for me": a selection that suits the level. Beginner always includes
// plain SELECT, since every lesson at that level starts there.
export function pickSelection(
  difficulty: Difficulty,
  random: () => number = Math.random
): { elements: string[]; skills: string[] } {
  const { from, take } = SKILL_POOL[difficulty];
  const skills = sample(from, take, random);
  if (difficulty === 'beginner' && !skills.includes('basic_select')) {
    skills.unshift('basic_select');
  }
  return {
    elements: sample(DATA_OPTIONS.map((option) => option.value), DATA_TAKE[difficulty], random),
    skills,
  };
}

export interface LessonTask {
  // Stable within a lesson: "chapter-step".
  key: string;
  // Position across the whole lesson, from 0.
  position: number;
  chapter: number;
  step: StoryStep;
}

export interface LessonChapter {
  title: string | null;
  introduction: string | null;
  objectives: string[];
  conclusion: string | null;
  tasks: LessonTask[];
}

export interface Lesson {
  title: string;
  context: string;
  chapters: LessonChapter[];
  tasks: LessonTask[];
}

const isCourse = (story: Story | MultiChapterStory): story is MultiChapterStory => 'chapters' in story;

// A single lesson becomes a course of one untitled chapter.
export function toLesson(story: Story | MultiChapterStory): Lesson {
  const source = isCourse(story)
    ? story.chapters.map((chapter) => ({
        title: chapter.title,
        introduction: chapter.introduction,
        objectives: chapter.learning_objectives ?? [],
        conclusion: chapter.conclusion,
        steps: chapter.steps ?? [],
      }))
    : [{ title: null, introduction: null, objectives: [], conclusion: null, steps: story.steps ?? [] }];

  let position = 0;
  const chapters: LessonChapter[] = source.map(({ steps, ...chapter }, chapterIndex) => ({
    ...chapter,
    tasks: steps.map((step, stepIndex) => ({
      key: `${chapterIndex}-${stepIndex}`,
      position: position++,
      chapter: chapterIndex,
      step,
    })),
  }));

  return {
    title: story.title,
    context: isCourse(story) ? story.overall_context : story.context,
    chapters,
    tasks: chapters.flatMap((chapter) => chapter.tasks),
  };
}
