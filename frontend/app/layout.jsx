import "../src/styles.css";

export const metadata = {
  title: "MTU FORUM — новая платформа",
  description: "Новая версия MTU FORUM на React и Next.js",
  icons: { icon: "/static/img/favicon.svg" },
  manifest: "/manifest.webmanifest",
};

export const viewport = {
  width: "device-width",
  initialScale: 1,
  viewportFit: "cover",
};

export default function RootLayout({ children }) {
  return (
    <html lang="ru">
      <head>
        <meta name="theme-color" content="#0f766e" />
        <link rel="apple-touch-icon" href="/static/img/mtu-forum-mark.svg" />
        <link
          rel="stylesheet"
          href="/static/css/mtu-loader.css?v=20261211-clean"
        />
      </head>
      <body>{children}</body>
    </html>
  );
}
