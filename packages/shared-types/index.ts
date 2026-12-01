export type VerificationStatus = "verified" | "conflict" | "needs_review";
export type PublicationStatus = "pending" | "published" | "hidden" | "archived";
export type AssetKind =
  | "original"
  | "display"
  | "thumbnail"
  | "aligned"
  | "rolling_average"
  | "monthly_composite"
  | "annual_composite"
  | "contact_sheet"
  | "video";

export type BucketName =
  | "originals"
  | "public-photos"
  | "processed"
  | "films"
  | "contact-sheets";

export interface PublicPhotoAsset {
  id: string;
  assetKind: AssetKind;
  bucket: BucketName;
  storageKey: string;
  url: string;
  width: number | null;
  height: number | null;
  mimeType: string;
  byteSize: number;
}

export interface ArchivePhotoPublic {
  id: string;
  instagramMediaId: string;
  dayNumber: number;
  captureDate: string; // YYYY-MM-DD
  caption: string;
  extraText: string | null;
  verificationStatus: VerificationStatus;
  publicationStatus: PublicationStatus;
  cameraMetadata: Record<string, string>;
  displayUrl: string;
  thumbnailUrl: string;
  alignedUrl: string | null;
  width: number | null;
  height: number | null;
}

export interface ChronologyWarningRecord {
  id: string;
  importId: string | null;
  photoId: string | null;
  instagramMediaId: string | null;
  warningType: string;
  severity: "info" | "warning" | "error";
  message: string;
  dayNumber: number | null;
  captionDate: string | null;
  expectedDate: string | null;
  suggestedDayNumber: number | null;
  resolved: boolean;
  createdAt: string;
}

export interface ImportRecord {
  id: string;
  sourceName: string;
  sourceType: "zip" | "directory" | "manual";
  sourceDriveId: string | null;
  sourceChecksum: string;
  importStatus: string;
  startedAt: string;
  completedAt: string | null;
  recordsFound: number;
  recordsAdded: number;
  recordsSkipped: number;
  warningsCount: number;
  errorDetails: string | null;
}

export interface ArchiveStatsSummary {
  projectStartDate: string;
  currentDayNumber: number;
  latestCaptureDate: string | null;
  totalVerifiedPhotos: number;
  totalPublishedPhotos: number;
  conflictCount: number;
  needsReviewCount: number;
  missingDays: number[];
  duplicateDays: Record<string, string[]>;
  editions: number[];
}

export interface CompositeArtifact {
  id: string;
  kind: "rolling_average" | "monthly_composite" | "annual_composite" | "contact_sheet" | "video";
  label: string;
  periodKey: string;
  url: string;
  width: number | null;
  height: number | null;
  frameCount: number | null;
  generatedAt: string;
  metadata: Record<string, unknown>;
}
