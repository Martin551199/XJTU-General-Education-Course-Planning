declare namespace Cloudflare {
  interface Env {
    DB?: D1Database;
    BUCKET?: R2Bucket;
    SYNC_UPLOAD_SECRET?: string;
  }
}
