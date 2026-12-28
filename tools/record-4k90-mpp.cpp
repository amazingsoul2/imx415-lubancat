// SPDX-License-Identifier: GPL-2.0
#include <rockchip/mpp_meta.h>
#include <rockchip/rk_mpi.h>

#include <array>
#include <cerrno>
#include <charconv>
#include <chrono>
#include <csignal>
#include <cstdint>
#include <fcntl.h>
#include <fstream>
#include <iostream>
#include <linux/videodev2.h>
#include <poll.h>
#include <stdexcept>
#include <string>
#include <system_error>
#include <sys/ioctl.h>
#include <unistd.h>
#include <utility>

namespace {
constexpr unsigned width = 3840, height = 2160, fps = 90;
constexpr unsigned frame_bytes = width * height * 3 / 2;
constexpr unsigned capture_buffers = 12, max_pending = 7;
constexpr int bitrate = 45000000;
using Clock = std::chrono::steady_clock;
volatile std::sig_atomic_t interrupted = 0;

void stop(int) { interrupted = 1; }

void check(MPP_RET result, const char* operation) {
    if (result != MPP_OK)
        throw std::runtime_error(std::string(operation) + ": " + std::to_string(result));
}

void ioctl_checked(int fd, unsigned long request, void* arg, const char* operation) {
    int result;
    do { result = ioctl(fd, request, arg); } while (result < 0 && errno == EINTR && !interrupted);
    if (result < 0) throw std::system_error(errno, std::generic_category(), operation);
}

struct VideoBuffer {
    v4l2_plane plane{};
    v4l2_buffer data{};
    VideoBuffer() {
        data.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
        data.memory = V4L2_MEMORY_MMAP;
        data.length = 1;
        data.m.planes = &plane;
    }
};

struct Capture {
    int fd = -1;
    std::array<int, capture_buffers> dma_fds;
    std::array<unsigned, capture_buffers> lengths{};
    unsigned count = 0;
    bool streaming = false;
    Capture() { dma_fds.fill(-1); }
    ~Capture() {
        if (streaming) {
            auto type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
            ioctl(fd, VIDIOC_STREAMOFF, &type);
        }
        for (int dma_fd : dma_fds)
            if (dma_fd >= 0) close(dma_fd);
        if (fd >= 0) close(fd);
    }

    void open_device(const char* path) {
        fd = open(path, O_RDWR | O_NONBLOCK | O_CLOEXEC);
        if (fd < 0) throw std::system_error(errno, std::generic_category(), path);
        v4l2_format format{};
        format.type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
        auto& pixel = format.fmt.pix_mp;
        pixel.width = width;
        pixel.height = height;
        pixel.pixelformat = V4L2_PIX_FMT_NV12;
        pixel.field = V4L2_FIELD_NONE;
        ioctl_checked(fd, VIDIOC_S_FMT, &format, "VIDIOC_S_FMT");
        if (pixel.width != width || pixel.height != height || pixel.pixelformat != V4L2_PIX_FMT_NV12 ||
            pixel.num_planes != 1 || pixel.plane_fmt[0].bytesperline != width ||
            pixel.plane_fmt[0].sizeimage < frame_bytes)
            throw std::runtime_error("The capture node must provide tightly packed 3840x2160 NV12 in one plane");

        v4l2_requestbuffers request{};
        request.type = format.type;
        request.memory = V4L2_MEMORY_MMAP;
        request.count = capture_buffers;
        ioctl_checked(fd, VIDIOC_REQBUFS, &request, "VIDIOC_REQBUFS");
        if (request.count <= max_pending + 1 || request.count > dma_fds.size())
            throw std::runtime_error("Camera returned an unsupported buffer count");
        count = request.count;
        for (unsigned index = 0; index < count; ++index) {
            VideoBuffer buffer;
            buffer.data.index = index;
            ioctl_checked(fd, VIDIOC_QUERYBUF, &buffer.data, "VIDIOC_QUERYBUF");
            lengths[index] = buffer.plane.length;
            v4l2_exportbuffer exported{};
            exported.type = format.type;
            exported.index = index;
            exported.flags = O_RDWR | O_CLOEXEC;
            ioctl_checked(fd, VIDIOC_EXPBUF, &exported, "VIDIOC_EXPBUF");
            dma_fds[index] = exported.fd;
            requeue(index);
        }
    }

    void start() {
        auto type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
        ioctl_checked(fd, VIDIOC_STREAMON, &type, "VIDIOC_STREAMON");
        streaming = true;
    }

    void finish() {
        auto type = V4L2_BUF_TYPE_VIDEO_CAPTURE_MPLANE;
        ioctl_checked(fd, VIDIOC_STREAMOFF, &type, "VIDIOC_STREAMOFF");
        streaming = false;
    }

    bool dequeue(VideoBuffer& buffer, int timeout_ms) {
        pollfd event{fd, POLLIN, 0};
        const int ready = poll(&event, 1, timeout_ms);
        if (ready == 0 || (ready < 0 && errno == EINTR)) return false;
        if (ready < 0) throw std::system_error(errno, std::generic_category(), "V4L2 poll");
        if (event.revents & (POLLERR | POLLHUP | POLLNVAL))
            throw std::runtime_error("V4L2 poll reported a device error");
        if (ioctl(fd, VIDIOC_DQBUF, &buffer.data) < 0) {
            if (errno == EAGAIN || errno == EINTR) return false;
            throw std::system_error(errno, std::generic_category(), "VIDIOC_DQBUF");
        }
        if (buffer.data.index >= count || (buffer.data.flags & V4L2_BUF_FLAG_ERROR) ||
            buffer.plane.data_offset != 0 || buffer.plane.bytesused < frame_bytes ||
            buffer.plane.bytesused > lengths[buffer.data.index])
            throw std::runtime_error("Camera returned an invalid NV12 buffer");
        return true;
    }

    void requeue(unsigned index) {
        VideoBuffer buffer;
        buffer.data.index = index;
        ioctl_checked(fd, VIDIOC_QBUF, &buffer.data, "VIDIOC_QBUF");
    }
};

struct Frame {
    MppFrame handle{};
    ~Frame() { if (handle) mpp_frame_deinit(&handle); }
};

struct Packet {
    MppPacket handle{};
    ~Packet() { if (handle) mpp_packet_deinit(&handle); }
};

struct Encoder {
    MppCtx context{};
    MppApi* api{};
    ~Encoder() { if (context) mpp_destroy(context); }

    void init() {
        check(mpp_create(&context, &api), "mpp_create");
        RK_S64 nonblock = MPP_POLL_NON_BLOCK;
        // Nonblocking input selects MPP's asynchronous encoder at initialization.
        check(api->control(context, MPP_SET_INPUT_TIMEOUT, &nonblock), "MPP input timeout");
        check(api->control(context, MPP_SET_OUTPUT_TIMEOUT, &nonblock), "MPP output timeout");
        check(mpp_init(context, MPP_CTX_ENC, MPP_VIDEO_CodingAVC), "mpp_init H.264");
        struct Config {
            MppEncCfg handle{};
            ~Config() { if (handle) mpp_enc_cfg_deinit(handle); }
        } config;
        check(mpp_enc_cfg_init(&config.handle), "mpp_enc_cfg_init");
        const std::pair<const char*, int> settings[] = {
            {"prep:width", width}, {"prep:height", height},
            {"prep:hor_stride", width}, {"prep:ver_stride", height},
            {"prep:format", MPP_FMT_YUV420SP}, {"rc:mode", MPP_ENC_RC_MODE_CBR},
            {"rc:bps_target", bitrate}, {"rc:bps_max", bitrate * 17 / 16},
            {"rc:bps_min", bitrate * 15 / 16},
            {"rc:fps_in_flex", 0}, {"rc:fps_in_num", fps}, {"rc:fps_in_denorm", 1},
            {"rc:fps_out_flex", 0}, {"rc:fps_out_num", fps}, {"rc:fps_out_denorm", 1},
            {"rc:gop", fps * 2}, {"codec:type", MPP_VIDEO_CodingAVC},
            {"h264:profile", 100}, {"h264:level", 60},
        };
        for (const auto& [name, value] : settings)
            check(mpp_enc_cfg_set_s32(config.handle, name, value), name);
        check(api->control(context, MPP_ENC_SET_CFG, config.handle), "MPP_ENC_SET_CFG");
        MppEncHeaderMode mode = MPP_ENC_HEADER_MODE_EACH_IDR;
        check(api->control(context, MPP_ENC_SET_HEADER_MODE, &mode), "MPP_ENC_SET_HEADER_MODE");
    }

    void prepare(Frame& frame, int fd, unsigned length, unsigned index) {
        check(mpp_frame_init(&frame.handle), "mpp_frame_init");
        MppBufferInfo info{};
        info.type = MPP_BUFFER_TYPE_DRM;
        info.fd = fd;
        info.size = length;
        MppBuffer buffer{};
        check(mpp_buffer_import(&buffer, &info), "mpp_buffer_import");
        mpp_frame_set_width(frame.handle, width);
        mpp_frame_set_height(frame.handle, height);
        mpp_frame_set_hor_stride(frame.handle, width);
        mpp_frame_set_ver_stride(frame.handle, height);
        mpp_frame_set_fmt(frame.handle, MPP_FMT_YUV420SP);
        mpp_frame_set_pts(frame.handle, index);
        mpp_frame_set_buffer(frame.handle, buffer);
        mpp_buffer_put(buffer);
    }
};

struct Pending {
    unsigned buffer_index{}, sequence{};
    std::int64_t dequeue_us{}, driver_us{};
};

void record(const char* device, unsigned target, const char* raw_path, const char* csv_path) {
    std::ofstream raw(raw_path, std::ios::binary), csv(csv_path);
    if (!raw || !csv) throw std::runtime_error("Cannot create recording files");
    csv << "index,sequence,dequeue_us,driver_us,packet_us,bytes\n";
    Capture capture;
    capture.open_device(device);
    Encoder encoder;  // Destroy MPP before closing the camera and its DMA-BUFs.
    encoder.init();
    capture.start();
    for (unsigned i = 0; i < 30; ++i) {
        VideoBuffer buffer;
        if (!capture.dequeue(buffer, 500)) throw std::runtime_error("Camera warmup timed out or was interrupted");
        capture.requeue(buffer.data.index);
    }

    const auto start = Clock::now();
    const auto elapsed = [&] {
        return std::chrono::duration_cast<std::chrono::microseconds>(Clock::now() - start).count();
    };
    auto last_progress = start;
    unsigned submitted = 0, received = 0;
    Frame waiting;
    Pending next;
    std::array<Pending, max_pending> pending{};
    while (received < target && !interrupted) {
        if (Clock::now() - last_progress > std::chrono::seconds(3))
            throw std::runtime_error("Timed out waiting for encoded frames");
        if (submitted < target && submitted - received < max_pending) {
            if (!waiting.handle) {
                VideoBuffer buffer;
                if (capture.dequeue(buffer, submitted == received ? 200 : 2)) {
                    const auto& data = buffer.data;
                    next = {data.index, data.sequence, elapsed(),
                            static_cast<std::int64_t>(data.timestamp.tv_sec) * 1000000 + data.timestamp.tv_usec};
                    encoder.prepare(waiting, capture.dma_fds[data.index], capture.lengths[data.index], submitted);
                }
            }
            if (waiting.handle) {
                const auto result = encoder.api->encode_put_frame(encoder.context, waiting.handle);
                if (result == MPP_OK) {
                    pending[submitted++ % max_pending] = next;
                    waiting.handle = nullptr;  // MPP returns the frame on its completion packet.
                } else if (result != MPP_NOK && result != MPP_ERR_BUFFER_FULL && result != MPP_ERR_TIMEOUT) {
                    check(result, "encode_put_frame");
                }
            }
        }
        if (submitted == received) continue;
        Packet packet;
        const auto result = encoder.api->encode_get_packet(encoder.context, &packet.handle);
        if (result == MPP_NOK && !packet.handle) continue;
        check(result, "encode_get_packet");
        if (!packet.handle) continue;
        Frame completed;
        check(mpp_meta_get_frame(mpp_packet_get_meta(packet.handle), KEY_INPUT_FRAME, &completed.handle),
              "MPP output input-frame metadata");
        const auto bytes = mpp_packet_get_length(packet.handle);
        if (!completed.handle || !bytes || mpp_packet_is_partition(packet.handle) ||
            mpp_packet_get_pts(packet.handle) != received)
            throw std::runtime_error("Unexpected or out-of-order MPP packet");
        const auto& frame = pending[received % max_pending];
        // The V4L2 slot becomes reusable only after MPP has completed this frame.
        mpp_frame_deinit(&completed.handle);
        capture.requeue(frame.buffer_index);
        raw.write(static_cast<const char*>(mpp_packet_get_pos(packet.handle)), bytes);
        csv << received << ',' << frame.sequence << ',' << frame.dequeue_us << ','
            << frame.driver_us << ',' << elapsed() << ',' << bytes << '\n';
        last_progress = Clock::now();
        if (++received % fps == 0) {
            raw.flush();
            csv.flush();
            std::cout << "Encoded " << received << '/' << target << " frames\n" << std::flush;
        }
        if (!raw || !csv) throw std::runtime_error("Recording write failed");
    }
    if (interrupted) throw std::runtime_error("Recording interrupted");
    capture.finish();
    raw.close();
    csv.close();
    if (!raw || !csv) throw std::runtime_error("Recording close failed");
}
}  // namespace

int main(int argc, char** argv) {
    unsigned frames = 0;
    if (argc != 5) {
        std::cerr << "Usage: record-4k90-mpp DEVICE FRAME_COUNT OUTPUT.h264 FRAMES.csv\n";
        return 2;
    }
    const std::string arg(argv[2]);
    const auto parsed = std::from_chars(arg.data(), arg.data() + arg.size(), frames);
    if (parsed.ec != std::errc{} || parsed.ptr != arg.data() + arg.size() || !frames) return 2;
    std::signal(SIGINT, stop);
    std::signal(SIGTERM, stop);
    try {
        record(argv[1], frames, argv[3], argv[4]);
        return 0;
    } catch (const std::exception& error) {
        std::cerr << error.what() << '\n';
        return 1;
    }
}
