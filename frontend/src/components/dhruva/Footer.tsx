export default function Footer() {
  return (
    <footer className="bg-white border-t border-[#E2D9EC] py-8">
      <div className="max-w-[1280px] mx-auto px-4 sm:px-6 flex flex-col md:flex-row md:items-center justify-between gap-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <b className="font-head font-semibold text-base text-[#42265E]">DHRUVA AI</b>
            <span className="text-[13px] text-[#534A60]">
              Developed by Team Code Catalyst for the AU Bank Hackathon
            </span>
          </div>
          <p className="text-[13px] leading-5 text-[#534A60] max-w-[672px] mt-1">
            Informational-use disclaimer: DHRUVA AI is a hackathon prototype for conversational
            banking discovery and is not an official AU Bank application. Please verify final terms
            on official AU Bank channels and never share sensitive credentials.
          </p>
        </div>

        <span className="self-start md:self-center text-xs font-medium text-[#534A60] bg-[#F9F6FC] border border-[#E2D9EC] rounded-full px-3 py-1 whitespace-nowrap">
          Hackathon Prototype
        </span>
      </div>
    </footer>
  );
}
