import { FileText, Globe, MessageSquare, Mic, Search, Table2 } from 'lucide-react';

const CAPABILITIES = [
  {
    icon: Search,
    title: 'Intelligent conversational search',
    desc: 'Ask questions in plain everyday language instead of hunting through nested menus or lengthy PDFs.',
  },
  {
    icon: Globe,
    title: 'Multilingual assistance',
    desc: 'Switch effortlessly between English, Hindi, and Hinglish while keeping banking terminology accurate.',
  },
  {
    icon: Mic,
    title: 'Natural voice interaction',
    desc: 'Speak your question, review and edit the transcribed text, and listen to verified responses aloud.',
  },
  {
    icon: FileText,
    title: 'Source-grounded banking answers',
    desc: 'Every answer cites relevant official documents and clearly states when information is unavailable.',
  },
  {
    icon: Table2,
    title: 'Product comparison',
    desc: 'Review structured, side-by-side comparison tables for banking products and charges with source links.',
  },
  {
    icon: MessageSquare,
    title: 'Context-aware follow-up questions',
    desc: 'Continue the conversation naturally or switch between Chat and Search without losing session context.',
  },
];

export default function FeatureSection() {
  return (
    <section id="features" className="bg-white border-y border-[#E2D9EC] py-12 sm:py-20">
      <div className="max-w-[1280px] mx-auto px-4 sm:px-6">
        <h2 className="font-head font-bold text-2xl sm:text-4xl tracking-[-0.5px] text-[#1F122B]">
          Designed for clear, reliable banking discovery
        </h2>
        <p className="text-[15px] leading-6 text-[#534A60] max-w-[672px] mt-2">
          Six core capabilities built to make official banking information effortless to find,
          compare, and understand.
        </p>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 sm:gap-6 mt-8">
          {CAPABILITIES.map(({ icon: Icon, title, desc }) => (
            <article
              key={title}
              className="bg-[#FFFFFF] border border-[#E2D9EC] rounded-2xl p-6 flex flex-col gap-2"
            >
              <div className="w-10 h-10 bg-white border border-[#E2D9EC] grid place-items-center mb-2 text-[#42265E]" aria-hidden="true">
                <Icon className="w-5 h-5" />
              </div>
              <h3 className="font-head font-semibold text-base text-[#1F122B]">{title}</h3>
              <p className="text-[15px] leading-6 text-[#534A60]">{desc}</p>
            </article>
          ))}
        </div>
      </div>
    </section>
  );
}
