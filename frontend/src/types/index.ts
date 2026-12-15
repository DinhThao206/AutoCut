export interface WordInfo {
  word: string;
  start: number;
  end: number;
}

export interface Sentence {
  id: string;
  start: number;
  end: number;
  text: string;
  words?: WordInfo[];
}

export interface TranscriptData {
  video: string;
  duration: number;
  sentences: Sentence[];
}

export interface VideoPart {
  part: number;
  start: number;
  end: number;
  file: string;
}

export interface Segment {
  id: string;
  section_no: number;
  section: string;
  topic_no: number;
  topic: string;
  slug: string;
  start_id: string;
  end_id: string;
  start: number;
  end: number;
  parts: VideoPart[];
  videoTitle?: string;
  videoIndex?: number;
  isAppended?: boolean;
}

export interface JoinedVideoClip {
  id: string;
  videoId?: number;
  title: string;
  fileName: string;
  url: string;
  duration: number;
  startOffset: number;
  endOffset: number;
  gradientBg?: string;
}

export interface SegmentsData {
  videoId?: number;
  video: string;
  lesson: string;
  mode: string;
  reviewed: boolean;
  segments: Segment[];
}

export interface User {
  id: string;
  username: string;
  name: string;
  fullName?: string;
  role: string;
  email: string;
  avatar: string;
  avatarColor: string;
  mustChangePassword?: boolean;
  storageUsedBytes?: number;
  storageLimitBytes?: number;
}

export interface VideoLibraryItem {
  id: string;
  videoId?: number;
  name: string;
  lesson: string;
  title: string;
  url: string;
  duration: number;
  status: "edited" | "pending" | "added";
  statusLabel: string;
  category: string;
  segmentsCount: number;
  updatedAt: string;
  segments: Segment[];
  transcript?: TranscriptData;
}

export interface VideoHighlight {
  id: number;
  videoId: number;
  title: string;
  reason: string;
  score: number;
  startId?: string | null;
  endId?: string | null;
  startSec: number;
  endSec: number;
  source: "AI" | "USER";
  selected: boolean;
}

