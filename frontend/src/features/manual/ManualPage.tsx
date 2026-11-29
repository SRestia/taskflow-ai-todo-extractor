import { ArrowLeft, ArrowRight, BookOpen, CheckCircle2, KeyRound, Laptop, Link2, Mail, MessageSquare, Printer, Search, Video } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";

import { manualChapters as sourceChapters } from "./chapters.generated";
import "./manual.css";

const chapterDetails = [
  { label: "How connections work", description: "Understand accounts, OAuth credentials and AI keys.", icon: BookOpen },
  { label: "Local deployment", description: "Start TaskFlow, enable HTTPS and set callback URLs.", icon: Laptop },
  { label: "Google / Gmail", description: "Create a Google app and connect your inbox.", icon: Mail },
  { label: "Slack", description: "Set up a Slack app with read-only channel access.", icon: MessageSquare },
  { label: "Zoom", description: "Connect meeting metadata and cloud transcripts.", icon: Video },
  { label: "Microsoft / Outlook", description: "Register an app for read-only Outlook access.", icon: Mail },
  { label: "Connect in TaskFlow", description: "Apply server settings and authorize your accounts.", icon: Link2 },
  { label: "Your AI API key", description: "Choose an extraction engine and bring your own key.", icon: KeyRound },
  { label: "Verify & disconnect", description: "Check your first sync and manage account access.", icon: CheckCircle2 },
  { label: "Troubleshooting", description: "Resolve callback, permission and connection errors.", icon: Search },
  { label: "References", description: "Official documentation and screenshot notes.", icon: BookOpen },
];

// One reading order for the overview, directory, picker and adjacent links.
const guideGroups = [
  { label: "Start using TaskFlow", description: "The essentials for everyone, even on an already configured server.", indexes: [0, 6, 7, 8], secondary: false },
  { label: "Connect a provider", description: "Setting up your own apps? Choose only the services you use.", indexes: [2, 3, 4, 5], secondary: false },
  { label: "Deploy your own server", description: "For the person installing and configuring TaskFlow.", indexes: [1], secondary: true },
  { label: "Help & reference", description: "Come back here when you need a fix or further reading.", indexes: [9, 10], secondary: true },
].map((group) => ({ ...group, chapters: group.indexes.map((index) => ({ ...sourceChapters[index], ...chapterDetails[index] })) }));
const manualChapters = guideGroups.flatMap((group) => group.chapters);

export function ManualPage() {
  const { hash } = useLocation();
  const navigate = useNavigate();
  const heading = useRef<HTMLHeadingElement>(null);
  const previousHash = useRef(hash);
  const chapterIndex = manualChapters.findIndex((chapter) => `#${chapter.id}` === hash);
  const chapter = manualChapters[chapterIndex];

  useEffect(() => {
    if (previousHash.current !== hash) {
      window.scrollTo({ top: 0, behavior: "instant" });
      heading.current?.focus({ preventScroll: true });
      previousHash.current = hash;
    }
  }, [hash]);

  return <div className="manual-page min-w-0" lang="en">
    <div className="mb-6 flex flex-wrap items-center justify-between gap-3">
      {chapter ? <Link to="/manual" className="secondary-button"><ArrowLeft className="h-4 w-4" aria-hidden />All guides</Link>
        : <p className="eyebrow">English edition · Updated 28 October 2026</p>}
      <a href={`/guides/connect-accounts/index.html${chapter ? hash : ""}`} target="_blank" rel="noreferrer" className="secondary-button"><Printer className="h-4 w-4" aria-hidden />Printable manual</a>
    </div>

    {!chapter ? <>
      <div className="surface mb-6 grid gap-5 rounded-xl p-5 sm:grid-cols-[1fr_auto] sm:items-center md:p-6">
        <div>
          <p className="eyebrow mb-2 text-sea">Start here</p>
          <h2 ref={heading} tabIndex={-1} className="display text-2xl outline-none">Your accounts. Your workspace.</h2>
          <p className="mt-2 max-w-2xl text-sm leading-6 text-steel">Set up once, then connect the sources you use. Each guide includes exact settings, callback URLs and English screenshots.</p>
        </div>
        <Link to="/manual#start" className="primary-button">Read the essentials<ArrowRight className="h-4 w-4" aria-hidden /></Link>
      </div>
      <nav aria-label="Manual chapters" className="space-y-9">
        {guideGroups.map((group) => <section key={group.label} aria-label={group.label} className={group.secondary ? "border-t border-line pt-6" : ""}>
          <div className="mb-4"><h2 className="text-base font-semibold text-ink">{group.label}</h2><p className="mt-1 text-sm text-faint">{group.description}</p></div>
          <div className={group.secondary ? "grid gap-x-8 gap-y-3 lg:grid-cols-2" : "grid gap-4 sm:grid-cols-2 2xl:grid-cols-4"}>
            {group.chapters.map((item) => {
              const Icon = item.icon;
              return <Link key={item.id} to={`/manual#${item.id}`} className={group.secondary ? "group flex items-start gap-3 rounded-lg p-3 transition hover:bg-cloud focus-visible:outline focus-visible:outline-2 focus-visible:outline-sea" : "surface group min-w-0 rounded-xl p-5 transition hover:border-steel/50 hover:bg-mist/50 focus-visible:outline focus-visible:outline-2 focus-visible:outline-sea"}>
                <Icon className={group.secondary ? "mt-1 h-4 w-4 shrink-0 text-faint" : "mb-4 h-5 w-5 text-sea"} strokeWidth={1.5} aria-hidden />
                <div className="min-w-0 flex-1"><h3 className="flex items-center justify-between gap-3 font-semibold text-ink">{item.label}<ArrowRight className="h-4 w-4 shrink-0 text-faint transition group-hover:translate-x-1" aria-hidden /></h3>
                <p className="mt-2 text-sm leading-6 text-steel">{item.description}</p></div>
              </Link>;
            })}
          </div>
        </section>)}
      </nav>
    </> : <>
      <div className="manual-chapter-layout">
      <div className="manual-reading-column">
      <div className="mb-6 flex flex-wrap items-center justify-between gap-3 border-b border-line pb-4">
        <p className="eyebrow">{guideGroups.find((group) => group.chapters.some((item) => item.id === chapter.id))?.label}</p>
        <label className="flex max-w-full items-center gap-3 text-sm text-steel xl:hidden">Jump to
          <select aria-label="Choose a manual chapter" className="toolbar-control min-w-0 max-w-[15rem]" value={chapter.id} onChange={(event) => navigate(`/manual#${event.target.value}`)}>
            {guideGroups.map((group) => <optgroup key={group.label} label={group.label}>{group.chapters.map((item) => <option key={item.id} value={item.id}>{item.label}</option>)}</optgroup>)}
          </select>
        </label>
      </div>
      <article className="manual-article" aria-labelledby="manual-chapter-title">
        <h2 ref={heading} tabIndex={-1} id="manual-chapter-title" className="display mb-7 text-[28px] leading-tight outline-none">{chapter.title}</h2>
        {chapter.content}
      </article>
      <nav aria-label="Adjacent chapters" className="manual-pagination">
        <Link to={chapterIndex > 0 ? `/manual#${manualChapters[chapterIndex - 1].id}` : "/manual"} className="manual-page-link" rel={chapterIndex > 0 ? "prev" : undefined}>
          <ArrowLeft className="h-5 w-5 shrink-0 text-steel" aria-hidden />
          <span className="min-w-0"><span className="eyebrow block mb-1">{chapterIndex > 0 ? "Previous guide" : "Overview"}</span>{" "}<span className="font-semibold">{chapterIndex > 0 ? manualChapters[chapterIndex - 1].label : "All guides"}</span></span>
        </Link>
        <Link to={chapterIndex < manualChapters.length - 1 ? `/manual#${manualChapters[chapterIndex + 1].id}` : "/manual"} className="manual-page-link manual-page-link-next" rel={chapterIndex < manualChapters.length - 1 ? "next" : undefined}>
          <span className="min-w-0"><span className="eyebrow block mb-1">{chapterIndex < manualChapters.length - 1 ? "Next guide" : "Finished reading"}</span>{" "}<span className="font-semibold">{chapterIndex < manualChapters.length - 1 ? manualChapters[chapterIndex + 1].label : "Back to all guides"}</span></span>
          <ArrowRight className="h-5 w-5 shrink-0 text-sea" aria-hidden />
        </Link>
      </nav>
      </div>
      <aside className="manual-chapter-rail" aria-label="Guide directory">
        <p className="eyebrow mb-4 px-3">In this manual</p>
        <nav aria-label="All manual chapters">
          {guideGroups.map((group) => <div key={group.label} className="mb-5 last:mb-0">
            <p className="eyebrow mb-2 px-3 text-[10px]">{group.label}</p>
            {group.chapters.map((item) => <Link key={item.id} to={`/manual#${item.id}`} aria-current={item.id === chapter.id ? "page" : undefined} className={`block rounded-r-lg border-l-2 px-3 py-2 text-sm transition ${item.id === chapter.id ? "border-sea bg-cloud font-semibold text-ink" : "border-transparent text-steel hover:bg-cloud hover:text-ink"}`}>{item.label}</Link>)}
          </div>)}
        </nav>
        <p className="mt-5 border-t border-line px-3 pt-4 text-xs leading-5 text-faint">English edition<br />Screenshots open at full size.</p>
      </aside>
      </div>
    </>}
  </div>;
}
