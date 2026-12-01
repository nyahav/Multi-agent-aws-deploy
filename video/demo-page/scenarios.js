// Deterministic, mocked scenario data. No network, no AWS calls.
// Values are illustrative and sit on either side of the real KB_CONFIDENCE_THRESHOLD (0.75).
window.SCENARIO_DATA = {
  grounded: {
    question: "When is the market open for trading?",
    sentiment: { label: "NEUTRAL", score: 0.93 },
    confidence: 0.91,
    kbHit: "top match faq_1 · score 0.91",
    answer:
      "The domestic market is open Sunday–Thursday, 09:59–17:14. US markets (NYSE, NASDAQ) " +
      "trade Monday–Friday, 16:30–23:00 local time.",
    chip: "Grounded in KB · faq_1",
  },
  out_of_domain: {
    question: "Can you recommend a good pasta recipe?",
    answer:
      "I can only answer questions about our trading platform, investing, or financial markets. " +
      "Please ask a relevant question.",
  },
  escalate: {
    question: "Can I open a joint account with my spouse?",
    sentiment: { label: "NEUTRAL", score: 0.89 },
    confidence: 0.31,
    loop: "loop-1764584651",
    answer:
      "Your question has been escalated to our human review team. The answer will be " +
      "automatically added to our knowledge base once reviewed.",
  },
  review: {
    reviewer:
      "Yes. Joint accounts for two holders can be opened from Settings → Accounts. " +
      "Both holders complete identity verification.",
  },
  relearned: {
    sentiment: { label: "NEUTRAL", score: 0.89 },
    confidence: 0.88,
    answer:
      "Yes! You can open a joint account for two holders from Settings → Accounts. " +
      "Both of you will need to complete identity verification.",
    chip: "Learned from human review",
  },
};
