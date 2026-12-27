/**
 * @portalr/ui: the kit app and admin build from.
 *
 * Its primitives are Base UI's, styled with portalr's tokens through Tailwind; `styles.css` holds
 * both.
 */

export { Account } from "./account";
export {
  AccountMenu,
  type AnalyticsAnswer,
  type Appearance,
  NOT_SAVED,
  type ReplayAnswer,
} from "./account-menu";
export { focusPageHeading, useHeadingAfterNavigation } from "./after-navigation";
export { Alert, type AlertTone } from "./alert";
export { AnsiText, type Run, runs } from "./ansi";
export { type AppHost, AppHostContext } from "./app-frame";
export { useAppearance } from "./appearance";
export { ApprovalDetails, ApprovalStanding } from "./approval";
export {
  ArtifactContent,
  capped,
  type Data,
  Diff,
  type Glance,
  glanceAt,
  json,
  kindIn,
  LONGEST_TITLE,
  markdown,
  plainTitle,
  type Renderer,
  type Renderers,
  type RevisionPart,
  rendererFor,
  type Shown,
  ShownContext,
} from "./artifacts";
export { Badge } from "./badge";
export { type Brand, BrandContext, brandName, pageTitle, useBrand, useUiName } from "./brand";
export { Breadcrumbs, CRUMB, type Crumb } from "./breadcrumbs";
export { Button, ButtonLink, type ButtonSize, type ButtonVariant } from "./button";
export { loadCapture } from "./capture";
export { Card } from "./card";
export {
  BarChart,
  type Datum,
  DonutChart,
  LineChart,
  MAX_SERIES,
  type Part,
  type Series,
} from "./chart";
export { formatDay, formatMoment, formatNumber } from "./chart-theme";
export type { ChartTokens } from "./chart-tokens";
export {
  ActionsMenu,
  ASK_FORM,
  ASK_USER,
  CommandButton,
  Composer,
  type GiveThumbs,
  Message,
  Messages,
  ModeSwitch,
  ProposalCard,
  prefetchStreaming,
  proposalTitle,
  proposedOn,
  Request,
  RunStatus,
  RunStrip,
  Streaming,
  Thumbs,
  useThumbItems,
} from "./chat";
export { Checkbox, type CheckboxChoice, CheckboxGroup } from "./checkbox";
export { ChoiceList, type ChoiceOption } from "./choice-list";
export { useColourBlind } from "./colour-blind";
export type { ComposerCommand, Ran } from "./composer-commands";
export { ComposerDock } from "./composer-dock";
export { ConfirmDialog } from "./confirm-dialog";
export { CopyButton } from "./copy-button";
export { type FormOf, PANELS, type PanelProps, type PanelRenderers } from "./dashboard-panels";
export { DashboardView } from "./dashboard-view";
export { Dialog, WholeDialog } from "./dialog";
export { Disclosure } from "./disclosure";
export { forgetWords, moveDraft } from "./drafts";
export { DropAnywhere } from "./drop-anywhere";
export { EmptyState } from "./empty-state";
export { ErrorState } from "./error-state";
export { failureLogged, failureSaid, signInRefused } from "./failure";
export { FailureAlert } from "./failure-alert";
export { FileCard, FileCards } from "./file-card";
export { FileButton, FileChooser } from "./file-chooser";
export {
  FileHolder,
  type Holder,
  PageCompare,
  type PagePair,
  type PageShown,
} from "./file-pages";
export { PageViewer, SheetTable, sheetsOf } from "./file-preview";
export { Heading } from "./heading";
export { unhidden } from "./hidden";
export { Icon } from "./icon";
export { IconButton } from "./icon-button";
export { type Glyph, glyphs } from "./icons";
export { type Beside, InlineArtifact } from "./inline-artifact";
export { IntegrationList, type IntegrationRow, type IntegrationSource } from "./integration-list";
export { IntegrationsContext, type IsEnabled } from "./integrations";
export { type Column, ItemTable } from "./item-table";
export { JsonView } from "./json-view";
export { type LineReveal, LogList } from "./log-list";
export { Markdown } from "./markdown";
export { Lockup, type Ui } from "./marks";
export { Menu, type MenuItem, RowMenu } from "./menu";
export { Ago, ago, Minute, Moment } from "./moment";
export { factsOf, fileSize, nativeFile } from "./native-file";
export { NewVersion, NewVersionOffer } from "./new-version";
export { NotFound } from "./not-found";
export { Num } from "./num";
export { retry, useLoaded } from "./on-demand";
export { BarTitle, PageBar } from "./page-bar";
export { PageHeader } from "./page-header";
export { PageSwitch, PageSwitchLink } from "./page-switch";
export { PaletteFrame } from "./palette-frame";
export { PlaceTab, PlaceTabs } from "./place-tabs";
export { Plain } from "./plain";
export { Popover } from "./popover";
export { Progress } from "./progress";
export { Questions, type QuestionsAnswer } from "./questions";
export { RailShell } from "./rail-shell";
export { Revealing, type Sought, saidAt } from "./reveal";
export {
  type Compare,
  type More,
  ProposedChanges,
  type RevisionShown,
  Revisions,
} from "./revisions";
export { Row, RowLink, Rows } from "./rows";
export { FiredContext, firedOf, RulePipeline, rule } from "./rule";
export { RunFailed } from "./run-failed";
export { RunLimited } from "./run-limited";
export { RuleRunStatus, RunList, type RunParts } from "./run-list";
export { safeHref } from "./safe-href";
export { SchemaForm } from "./schema-form";
export { ScrollRegion } from "./scroll-region";
export { SectionTitle } from "./section-title";
export { type Segment, SegmentedFilter } from "./segmented-filter";
export { type Option, SelectField } from "./select-field";
export type { Sent } from "./sending";
export { SideItem, SideList } from "./side-list";
export { NavGroup, NavLink, SideNav } from "./side-nav";
export { SideShell } from "./side-shell";
export { SignIn } from "./sign-in";
export { Reading, Skeleton } from "./skeleton";
export { StatCard } from "./stat-card";
export { StatusBadge, type Tone } from "./status-badge";
export { useStoredSetting } from "./stored-setting";
export { principalOf } from "./submission-id";
export { Switch } from "./switch";
export { type Choice, Switcher, TenantSwitcher } from "./switcher";
export { Table } from "./table";
export { TextArea } from "./text-area";
export { TextField } from "./text-field";
export { type LinkVariant, TextLink } from "./text-link";
export { ThumbBar } from "./thumb-bar";
export { RunSteps, ToolCall, ToolCalls } from "./tool-call";
export { callWords } from "./tool-fold";
export { useCoarsePointer, usePhone, useTouch } from "./touch";
export { duration, type Reveal, type Standing, TraceView } from "./trace-view";
export { type Block, type Level, Tracker } from "./tracker";
export { type TrackerItem, TrackerItems, trackerName } from "./tracker-items";
export { askedOf, ProposalLine, reachWaiting, Tray, type Waiting } from "./tray";
export { type FormHost, FormHostContext, UI_RENDERERS } from "./ui-renderers";
export { plainName, type UploadItem, UploadList } from "./upload-list";
