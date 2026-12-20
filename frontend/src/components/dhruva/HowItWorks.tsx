import { FileText, Mic, Shield } from 'lucide-react';

const STEPS = [
  {
    step: 'Step 1',
    mint: false,
    icon: Mic,
    title: 'Ask a question using voice or text',
    desc: 'Type or speak naturally in English, Hindi, or Hinglish about products, charges, or banking terms.',
  },
  {
    step: 'Step 2',
    mint: true,
    icon: Shield,
    title: 'DHRUVA AI finds and verifies approved information',
    desc: 'The assistant retrieves matching official banking documentation and verifies every claim before replying.',
  },
  {
    step: 'Step 3',
    mint: false,
    icon: FileText,
    title: 'Receive a clear answer with official source links',
    desc: 'Read concise summaries, inspect comparison tables, or listen aloud with direct links to official sources.',
  },
];

export default function HowItWorks() {
  return (
    <section id="how" className="py-12 sm:py-16">
      <div className="max-w-[1280px] mx-auto px-4 sm:px-6">
        <h2 className="font-head font-bold text-2xl sm:text-4xl tracking-[-0.5px] text-[#1F122B]">
          How it works
        </h2>
        <p className="text-[15px] leading-6 text-[#534A60] max-w-[672px] mt-2">
          Three transparent steps from your question to verified official banking information.
        </p>

        <div className="grid grid-cols-1 md:grid-cols-3 gap-4 sm:gap-6 mt-8">
          {STEPS.map(({ step, mint, icon: Icon, title, desc }) => (
            <div
              key={step}
              className="bg-white border border-[#E2D9EC] rounded-2xl p-6 flex flex-col gap-4"
            >
              <div className="flex items-center justify-between">
                <span
                  className={`font-mono-label text-xs px-3 py-1 rounded-full border ${
                    mint
                      ? 'bg-[#EBE2F3] text-[#C84418] border-[#EBE2F3]'
                      : 'bg-[#F9F6FC] text-[#42265E] border-[#E2D9EC]'
                  }`}
                >
                  {step}
                </span>
                <Icon
                  className={`w-5 h-5 ${mint ? 'text-[#C84418]' : 'text-[#42265E]'}`}
                  aria-hidden="true"
                />
              </div>
              <h3 className="font-head font-semibold text-lg text-[#1F122B]">{title}</h3>
              <p className="text-[15px] leading-6 text-[#534A60]">{desc}</p>
            </div>
          ))}
        </div>
      </div>
    </section>
  );
}
