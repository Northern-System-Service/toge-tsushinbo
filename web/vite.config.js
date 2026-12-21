import { existsSync, readFileSync, readdirSync } from "node:fs";
import { defineConfig } from "vite";

// 組み込んだ部品（本番で使う依存。MapLibre の中にまとめられている部品も含む）の著作権表示とライセンスの文を、
// THIRD_PARTY_LICENSES.md に書き出す（公開した地図にも置かれる）。一覧は package-lock.json の、開発用でない物
// ライセンスの文のファイルが入っていない部品は、配布元のライセンスの文か、ライセンスの種類と入手先を書く
const NO_FILE = {
  // https://github.com/protomaps/PMTiles/blob/main/LICENSE
  pmtiles: `Copyright 2021 Protomaps LLC

Redistribution and use in source and binary forms, with or without modification, are permitted provided that the following conditions are met:

1. Redistributions of source code must retain the above copyright notice, this list of conditions and the following disclaimer.

2. Redistributions in binary form must reproduce the above copyright notice, this list of conditions and the following disclaimer in the documentation and/or other materials provided with the distribution.

3. Neither the name of the copyright holder nor the names of its contributors may be used to endorse or promote products derived from this software without specific prior written permission.

THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS" AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.`,
};
const thirdPartyLicenses = {
  name: "third-party-licenses",
  apply: "build",
  generateBundle() {
    const root = new URL("./", import.meta.url);
    const lock = JSON.parse(readFileSync(new URL("package-lock.json", root), "utf8"));
    const seen = new Set();
    const parts = [];
    for (const [path, info] of Object.entries(lock.packages)) {
      if (!path || info.dev) continue;
      const dir = new URL(`${path}/`, root);
      if (!existsSync(dir)) continue;
      const pkg = JSON.parse(readFileSync(new URL("package.json", dir), "utf8"));
      const id = `${pkg.name}@${pkg.version}`;
      if (seen.has(id)) continue;
      seen.add(id);
      const file = readdirSync(dir).find((f) => /^(licen[cs]e|copying)/i.test(f));
      const author = typeof pkg.author === "string" ? pkg.author : pkg.author?.name;
      const repo = typeof pkg.repository === "string" ? pkg.repository : pkg.repository?.url ?? pkg.homepage ?? "";
      const text = file ? readFileSync(new URL(file, dir), "utf8").trim()
        : NO_FILE[pkg.name] ?? `${pkg.license}${author ? `. Author: ${author}` : ""}. The package does not include a license file. Source: ${repo}`;
      parts.push(`## ${pkg.name} ${pkg.version} (${pkg.license})\n\n${text}\n`);
    }
    parts.sort();
    this.emitFile({
      type: "asset",
      fileName: "THIRD_PARTY_LICENSES.md",
      source: `# Third-party licenses\n\nThis map bundles the following packages.\n\n${parts.join("\n")}`,
    });
  },
};

// 公開するとき（.github/workflows/pages.yml）に、地図の URL（SITE_URL。最後に /）とリポジトリの URL（REPO_URL）が渡される。
// 「?」の中の README へのリンクと、共有したときの画像を、HTML の目印のコメントの所に入れる。手元で動かすときは入れない
const { SITE_URL = "", REPO_URL = "" } = process.env;
const links = {
  name: "site-links",
  transformIndexHtml(html, { path }) {
    const page = path.endsWith("timeline.html") ? "timeline.html" : "";
    return html
      .replace(/<!-- README_LINK.*?-->/, REPO_URL ? `<p><a href="${REPO_URL}/blob/HEAD/README.ja.md" target="_blank" rel="noopener">くわしい説明</a></p>` : "")
      .replace(/<!-- OGP_IMAGE.*?-->/, SITE_URL ? `<meta property="og:image" content="${SITE_URL}ogp.png" />\n    <meta property="og:url" content="${SITE_URL}${page}" />\n    <meta name="twitter:card" content="summary_large_image" />` : "");
  },
};

export default defineConfig({
  base: "./", // GitHub Pages では https://<名前>.github.io/<リポジトリ>/ の下に置くので、相対のパスで読む
  plugins: [links, thirdPartyLicenses],
  // maplibre-gl v6 は自分のファイルの場所からワーカーを探すので、事前のまとめ直しの対象から外す
  optimizeDeps: { exclude: ["maplibre-gl"] },
  // ページは地図の 1 つ（自分の道のページは公開版に入れていない）
  build: {
    rollupOptions: { input: { main: "index.html" } },
  },
});
