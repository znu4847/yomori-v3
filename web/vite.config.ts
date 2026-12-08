import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

const backend = `http://${process.env.YOMORI_HOST ?? "127.0.0.1"}:${process.env.YOMORI_PORT ?? "8710"}`;
const listen = {
  host: process.env.YOMORI_WEB_HOST ?? "127.0.0.1",
  port: Number(process.env.YOMORI_WEB_PORT ?? "8711"),
  strictPort: true,
  // Tailscale 이름으로 열 때 막히지 않게 한다.
  allowedHosts: [".ts.net"],
  // /admin은 Host를 그대로 넘긴다. sqladmin이 Host로 링크와 css 주소를 만들어서,
  // 바꾸면(changeOrigin) 127.0.0.1:8710으로 가는 링크가 나와 다른 기기에서 열리지 않는다.
  proxy: { "/api": backend, "/admin": { target: backend, changeOrigin: false } },
};

export default defineConfig({
  plugins: [react()],
  server: listen,
  preview: listen,
});
