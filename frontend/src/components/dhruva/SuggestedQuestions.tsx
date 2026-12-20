import { ArrowRight } from 'lucide-react';

interface SuggestedQuestionsProps {
  onSelectQuestion: (question: string) => void;
}

const JOURNEYS = [
  {
    category: 'Deposits',
    question: 'What did AU Small Finance Bank announce about FD and RD interest rates?',
  },
  {
    category: 'Cards',
    question: 'What are the AU Small Finance Bank credit card airport lounge terms and conditions?',
  },
  {
    category: 'Loans',
    question: 'What are the personal loan schedule of charges at AU Bank?',
  },
  {
    category: 'Debit Card & FD',
    question: 'What are the Debit Card and Fixed Deposit overdraft charges?',
  },
  {
    category: 'UPI & Terms',
    question: 'What are the AU Bank UPI terms and conditions for customer liability?',
  },
  {
    category: 'MSME Policy',
    question: 'What is the AU Bank policy on financing and rehabilitation for MSMEs?',
  },
  {
    category: 'Credit Card Fees',
    question: 'What are the AU Bank credit card late payment charges?',
  },
  {
    category: 'Minor Accounts',
    question: 'Can a minor open an account and who represents them?',
  },
];

export default function SuggestedQuestions({ onSelectQuestion }: SuggestedQuestionsProps) {
  return (
    <section id="journeys" className="bg-[#F9F6FC] border-t border-[#E2D9EC] py-12 sm:py-16">
      <div className="max-w-[1280px] mx-auto px-4 sm:px-6">
        <h2 className="font-head font-bold text-2xl sm:text-4xl tracking-[-0.5px] text-[#1F122B]">
          Explore common customer journeys
        </h2>
        <p className="text-[15px] leading-6 text-[#534A60] max-w-[672px] mt-2">
          Select any topic below to open DHRUVA AI and see how it answers with official source citations.
        </p>

        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4 mt-8">
          {JOURNEYS.map((j) => (
            <button
              key={j.question}
              type="button"
              onClick={() => onSelectQuestion(j.question)}
              className="text-left bg-white border border-[#E2D9EC] hover:border-[#42265E] hover:shadow-sm rounded-xl p-4 flex flex-col gap-2 transition focus:outline-none focus-visible:ring-2 focus-visible:ring-[#42265E]"
            >
              <span className="flex items-center justify-between w-full text-xs font-medium tracking-[0.25px] text-[#C84418]">
                {j.category}
                <ArrowRight className="w-4 h-4" aria-hidden="true" />
              </span>
              <strong className="font-head font-semibold text-base text-[#1F122B]">
                {j.question}
              </strong>
            </button>
          ))}
        </div>
      </div>
    </section>
  );
}
