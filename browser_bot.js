/**
 * Browser Streaming Bot for LiveKit (Node.js)
 *
 * This bot captures browser screenshots from FastAPI and streams them to LiveKit.
 * Follows the exact pattern from realtime/selenium_bot.py but uses FastAPI screenshots.
 */

import {
  Room,
  LocalVideoTrack,
  VideoSource,
  VideoFrame,
  VideoBufferType,
  TrackPublishOptions,
  TrackSource,
  VideoCodec,
} from "@livekit/rtc-node";
import axios from "axios";
import sharp from "sharp";

// Get command line arguments
const args = process.argv.slice(2);
if (args.length < 4) {
  console.log(
    "Usage: node browser_bot.js <serverUrl> <roomName> <token> <sessionId> [fastapiUrl]"
  );
  console.log(
    "Example: node browser_bot.js wss://test.livekit.cloud room-123 token session-123 http://localhost:8080"
  );
  process.exit(1);
}

const serverUrl = args[0];
const roomName = args[1];
const token = args[2];
const sessionId = args[3];
const fastapiUrl = args[4] || "http://localhost:8080";

console.log("=".repeat(60));
console.log("Browser Stream Bot (Node.js)");
console.log("=".repeat(60));
console.log(`Server URL: ${serverUrl}`);
console.log(`Room Name: ${roomName}`);
console.log(`Session ID: ${sessionId}`);
console.log(`FastAPI URL: ${fastapiUrl}`);
console.log("=".repeat(60));
console.log("");

class BrowserStreamBot {
  constructor(serverUrl, roomName, token, sessionId, fastapiUrl) {
    this.serverUrl = serverUrl;
    this.roomName = roomName;
    this.token = token;
    this.sessionId = sessionId;
    this.fastapiUrl = fastapiUrl;
    this.room = null;
    this.videoSource = null;
    this.running = true;
    this.lastSuccessfulFrame = null;
  }

  async start() {
    try {
      console.log("🔌 Connecting to LiveKit room...");
      await this.connectToLivekit();

      console.log("📹 Starting browser window stream...");
      await this.streamBrowserWindow();
    } catch (error) {
      console.error(`❌ Error: ${error}`);
      console.error(error.stack);
    } finally {
      await this.cleanup();
    }
  }

  async connectToLivekit() {
    try {
      // Create LiveKit room
      this.room = new Room();

      // Connect to room with options
      await this.room.connect(this.serverUrl, this.token, {
        autoSubscribe: true,
        dynacast: true,
      });
      console.log("✅ Connected to LiveKit room");
      console.log(`   Room name: ${this.room.name}`);
      console.log(
        `   Local participant: ${
          this.room.localParticipant?.identity || "None"
        }`
      );
    } catch (error) {
      console.error(`❌ Error connecting to LiveKit: ${error}`);
      console.error(error.stack);
      throw error;
    }
  }

  async streamBrowserWindow() {
    try {
      // Default dimensions (will be updated from first screenshot)
      let width = 1280;
      let height = 720;

      console.log(`📐 Starting with default dimensions: ${width}x${height}`);

      // Create video source
      let videoSource = new VideoSource(width, height);
      let track = LocalVideoTrack.createVideoTrack(
        "browser-window",
        videoSource
      );

      // Publish track with proper encoding options (required for video to work)
      // Note: videoEncoding is omitted because VideoEncoding class is not exported
      // LiveKit will use default encoding settings
      const options = new TrackPublishOptions();
      options.source = TrackSource.SOURCE_CAMERA;
      options.simulcast = true;
      options.videoCodec = VideoCodec.H264; // Use enum (number), not string
      // videoEncoding omitted - LiveKit will use defaults (typically good for most use cases)

      const publication = await this.room.localParticipant.publishTrack(
        track,
        options
      );
      console.log(`✅ Video track published: ${publication.trackSid}`);
      console.log("🎥 Streaming browser window to LiveKit room...");
      console.log("   Press Ctrl+C to stop\n");

      // Start capturing and streaming frames
      let frameCount = 0;
      const fps = 30;
      const frameInterval = 1.0 / fps;
      let lastLogTime = Date.now();

      while (this.running) {
        const frameStart = Date.now();
        let frameSent = false;

        try {
          // Get screenshot from FastAPI
          const response = await axios.get(
            `${this.fastapiUrl}/streaming/get-screenshot/${this.sessionId}`,
            {
              timeout: 15000, // 15s timeout to allow slow captures
              responseType: "json",
            }
          );

          if (response.status === 200 && response.data.screenshot) {
            const screenshotB64 = response.data.screenshot;

            // Decode base64 to buffer
            const imgBuffer = Buffer.from(screenshotB64, "base64");

            // Get image dimensions using sharp
            const metadata = await sharp(imgBuffer).metadata();
            const actualWidth = Math.floor(metadata.width);
            const actualHeight = Math.floor(metadata.height);

            // Update video source dimensions if they changed
            if (actualWidth !== width || actualHeight !== height) {
              console.log(
                `📐 Dimensions changed: ${width}x${height} -> ${actualWidth}x${actualHeight}`
              );
              width = actualWidth;
              height = actualHeight;
              // Recreate video source with new dimensions
              const newVideoSource = new VideoSource(width, height);
              const newTrack = LocalVideoTrack.createVideoTrack(
                "browser-window",
                newVideoSource
              );
              // Re-publish track
              const newPublication =
                await this.room.localParticipant.publishTrack(
                  newTrack,
                  options
                );
              console.log(
                `✅ Video track republished with new dimensions: ${newPublication.trackSid}`
              );
              // Update reference
              videoSource = newVideoSource;
              track = newTrack;
            }

            // Convert image to RGBA using sharp - ensure exact dimensions
            const rgbaBuffer = await sharp(imgBuffer)
              .resize(width, height, { fit: "fill" }) // Resize to exact dimensions
              .ensureAlpha() // Ensure alpha channel
              .raw()
              .toBuffer();

            // Verify buffer size matches expected (width * height * 4 bytes for RGBA)
            const expectedSize = width * height * 4;
            if (rgbaBuffer.length !== expectedSize) {
              console.error(
                `❌ Buffer size mismatch: expected ${expectedSize}, got ${rgbaBuffer.length}`
              );
              // Skip this frame
              continue;
            }

            // Create VideoFrame using correct API
            // Constructor signature: VideoFrame(data, width, height, type)
            const videoFrame = new VideoFrame(
              rgbaBuffer, // data (Uint8Array/Buffer) - FIRST parameter
              Number(width), // width
              Number(height), // height
              Number(VideoBufferType.RGBA) // type (VideoBufferType enum)
            );

            // Send frame to video source (capture_frame is NOT async, no await needed)
            videoSource.captureFrame(videoFrame);

            frameCount++;
            frameSent = true;
            this.lastSuccessfulFrame = videoFrame;

            // Log every second
            const currentTime = Date.now();
            if (currentTime - lastLogTime >= 1000) {
              const elapsed = (currentTime - frameStart) / 1000;
              console.log(
                `📊 Streaming: ${frameCount} frames sent (${fps} fps, last frame took ${elapsed.toFixed(
                  2
                )}s)`
              );
              lastLogTime = currentTime;
            }
          } else {
            console.warn("⚠️ No screenshot data in response");
          }
        } catch (error) {
          if (
            error.code === "ECONNABORTED" ||
            error.message?.includes("timeout")
          ) {
            // Timeout occurred - send last successful frame if available
            const elapsed = (Date.now() - frameStart) / 1000;
            console.warn(
              `⏱️ Screenshot request timed out after ${elapsed.toFixed(2)}s`
            );
            if (this.lastSuccessfulFrame !== null) {
              try {
                videoSource.captureFrame(this.lastSuccessfulFrame);
                console.debug("📸 Sent cached frame (timeout fallback)");
                frameSent = true;
              } catch (e) {
                console.error(`❌ Error sending cached frame: ${e}`);
              }
            }
          } else if (error.response?.status === 404) {
            // Session not found - this is a critical error
            console.error(
              `❌ Session ${this.sessionId} not found (404). Session may have been closed.`
            );
            // Try to send last frame if available, but log the issue
            if (this.lastSuccessfulFrame !== null) {
              try {
                videoSource.captureFrame(this.lastSuccessfulFrame);
                console.debug("📸 Sent cached frame (session not found)");
                frameSent = true;
              } catch (e) {
                console.error(`❌ Error sending cached frame: ${e}`);
              }
            } else {
              // No cached frame - this will result in black screen
              console.error(
                `❌ No cached frame available. Video will be black until session is restored.`
              );
            }
          } else {
            console.error(
              `⚠️ Error capturing frame: ${error.message}${
                error.response ? ` (${error.response.status})` : ""
              }`
            );
          }
        }

        // If we didn't send a frame and have a cached one, send it
        if (!frameSent && this.lastSuccessfulFrame !== null) {
          try {
            videoSource.captureFrame(this.lastSuccessfulFrame);
            console.debug("📸 Sent cached frame (error fallback)");
          } catch (e) {
            console.error(`❌ Error sending cached frame: ${e}`);
          }
        }

        // Maintain frame rate
        const elapsed = (Date.now() - frameStart) / 1000;
        const sleepTime = Math.max(0, frameInterval - elapsed);
        if (sleepTime > 0) {
          await new Promise((resolve) => setTimeout(resolve, sleepTime * 1000));
        } else {
          // If we're running behind, log it
          if (elapsed > frameInterval * 1.5) {
            console.warn(
              `⚠️ Frame capture took ${elapsed.toFixed(
                3
              )}s (target: ${frameInterval.toFixed(3)}s)`
            );
          }
        }
      }
    } catch (error) {
      console.error(`❌ Error streaming: ${error}`);
      console.error(error.stack);
      throw error;
    }
  }

  async cleanup() {
    console.log("\n🧹 Cleaning up...");
    this.running = false;

    if (this.room) {
      try {
        await this.room.disconnect();
        console.log("✅ Disconnected from LiveKit");
      } catch (error) {
        console.error(`⚠️ Error disconnecting: ${error}`);
      }
    }
  }
}

async function main() {
  const bot = new BrowserStreamBot(
    serverUrl,
    roomName,
    token,
    sessionId,
    fastapiUrl
  );
  await bot.start();
}

// Handle graceful shutdown
process.on("SIGINT", async () => {
  console.log("\n🛑 Interrupted by user");
  process.exit(0);
});

// Run main if this is the main module
main().catch((error) => {
  console.error("Fatal error:", error);
  process.exit(1);
});

export { BrowserStreamBot };
