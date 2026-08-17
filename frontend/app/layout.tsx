import "./globals.css";

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body>
        <div className="banner">
          POC only — not the official 1930 / NCRP service. Use a test number. Do not share OTPs, PINs, CVVs, or passwords.
        </div>
        {children}
      </body>
    </html>
  );
}
