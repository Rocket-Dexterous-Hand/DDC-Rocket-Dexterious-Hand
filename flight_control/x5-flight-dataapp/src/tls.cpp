#ifndef _GNU_SOURCE
#define _GNU_SOURCE
#endif

#include "tls.hpp"

#include <arpa/inet.h>
#include <netdb.h>
#include <netinet/tcp.h>
#include <openssl/err.h>
#include <openssl/x509.h>
#include <sys/socket.h>
#include <sys/stat.h>
#include <sys/time.h>
#include <sys/un.h>
#include <unistd.h>

#include <array>
#include <cerrno>
#include <cstring>
#include <stdexcept>

namespace s600 {
namespace {

void enable_socket_timeouts(int socket) {
  timeval timeout{};
  timeout.tv_sec = 3;
  setsockopt(socket, SOL_SOCKET, SO_RCVTIMEO, &timeout, sizeof(timeout));
  setsockopt(socket, SOL_SOCKET, SO_SNDTIMEO, &timeout, sizeof(timeout));
}

SslContextPtr make_context(const TlsFiles& files, bool server) {
  const auto* method = server ? TLS_server_method() : TLS_client_method();
  SslContextPtr context(SSL_CTX_new(method));
  if (!context) {
    throw std::runtime_error("SSL_CTX_new failed: " + openssl_error());
  }
  SSL_CTX_set_min_proto_version(context.get(), TLS1_2_VERSION);
  if (SSL_CTX_load_verify_locations(context.get(), files.ca.c_str(), nullptr) != 1 ||
      SSL_CTX_use_certificate_chain_file(context.get(), files.certificate.c_str()) != 1 ||
      SSL_CTX_use_PrivateKey_file(context.get(), files.key.c_str(), SSL_FILETYPE_PEM) != 1 ||
      SSL_CTX_check_private_key(context.get()) != 1) {
    throw std::runtime_error("failed to load TLS identity: " + openssl_error());
  }
  SSL_CTX_set_verify(context.get(), SSL_VERIFY_PEER |
                                        (server ? SSL_VERIFY_FAIL_IF_NO_PEER_CERT : 0),
                     nullptr);
  return context;
}

sockaddr_un unix_address(const std::string& path) {
  if (path.size() >= sizeof(sockaddr_un::sun_path)) {
    throw std::runtime_error("Unix Socket path is too long");
  }
  sockaddr_un address{};
  address.sun_family = AF_UNIX;
  std::memcpy(address.sun_path, path.c_str(), path.size() + 1);
  return address;
}

sockaddr_in resolve_ipv4(const std::string& host, std::uint16_t port) {
  addrinfo hints{};
  hints.ai_family = AF_INET;
  hints.ai_socktype = SOCK_STREAM;
  addrinfo* raw_result = nullptr;
  const auto service = std::to_string(port);
  const int result = getaddrinfo(host.c_str(), service.c_str(), &hints, &raw_result);
  if (result != 0 || raw_result == nullptr) {
    throw std::runtime_error("cannot resolve " + host + ": " + gai_strerror(result));
  }
  std::unique_ptr<addrinfo, decltype(&freeaddrinfo)> addresses(raw_result, freeaddrinfo);
  sockaddr_in address = *reinterpret_cast<sockaddr_in*>(addresses->ai_addr);
  address.sin_port = htons(port);
  return address;
}

}  // namespace

void FileDescriptorDeleter::operator()(int* descriptor) const {
  if (descriptor != nullptr) {
    if (*descriptor >= 0) {
      close(*descriptor);
    }
    delete descriptor;
  }
}

SslContextPtr make_client_context(const TlsFiles& files) {
  return make_context(files, false);
}

SslContextPtr make_server_context(const TlsFiles& files) {
  return make_context(files, true);
}

FileDescriptor connect_tcp(const std::string& host, std::uint16_t port) {
  FileDescriptor socket_fd(new int(socket(AF_INET, SOCK_STREAM, 0)));
  if (*socket_fd < 0) {
    throw std::runtime_error(std::string("TCP socket failed: ") + std::strerror(errno));
  }
  enable_socket_timeouts(*socket_fd);
  const auto address = resolve_ipv4(host, port);
  if (connect(*socket_fd, reinterpret_cast<const sockaddr*>(&address), sizeof(address)) != 0) {
    throw std::runtime_error("TCP connect failed: " + std::string(std::strerror(errno)));
  }
  int enabled = 1;
  setsockopt(*socket_fd, IPPROTO_TCP, TCP_NODELAY, &enabled, sizeof(enabled));
  return socket_fd;
}

FileDescriptor connect_unix(const std::string& path) {
  FileDescriptor socket_fd(new int(socket(AF_UNIX, SOCK_STREAM, 0)));
  if (*socket_fd < 0) {
    throw std::runtime_error(std::string("Unix Socket failed: ") + std::strerror(errno));
  }
  enable_socket_timeouts(*socket_fd);
  const auto address = unix_address(path);
  if (connect(*socket_fd, reinterpret_cast<const sockaddr*>(&address), sizeof(address)) != 0) {
    throw std::runtime_error("Unix Socket connect failed: " + std::string(std::strerror(errno)));
  }
  return socket_fd;
}

FileDescriptor make_tcp_listener(const std::string& host, std::uint16_t port) {
  FileDescriptor socket_fd(new int(socket(AF_INET, SOCK_STREAM, 0)));
  if (*socket_fd < 0) {
    throw std::runtime_error(std::string("TCP listener failed: ") + std::strerror(errno));
  }
  int enabled = 1;
  setsockopt(*socket_fd, SOL_SOCKET, SO_REUSEADDR, &enabled, sizeof(enabled));
  const auto address = resolve_ipv4(host, port);
  if (bind(*socket_fd, reinterpret_cast<const sockaddr*>(&address), sizeof(address)) != 0 ||
      listen(*socket_fd, 64) != 0) {
    throw std::runtime_error("TCP bind/listen failed: " + std::string(std::strerror(errno)));
  }
  return socket_fd;
}

FileDescriptor make_unix_listener(const std::string& path) {
  FileDescriptor socket_fd(new int(socket(AF_UNIX, SOCK_STREAM, 0)));
  if (*socket_fd < 0) {
    throw std::runtime_error(std::string("Unix listener failed: ") + std::strerror(errno));
  }
  struct stat info {};
  if (lstat(path.c_str(), &info) == 0) {
    if (!S_ISSOCK(info.st_mode) || unlink(path.c_str()) != 0) {
      throw std::runtime_error("Unix Socket path exists and is not a removable socket");
    }
  }
  const auto address = unix_address(path);
  if (bind(*socket_fd, reinterpret_cast<const sockaddr*>(&address), sizeof(address)) != 0 ||
      chmod(path.c_str(), 0666) != 0 || listen(*socket_fd, 64) != 0) {
    throw std::runtime_error("Unix Socket bind/listen failed: " +
                             std::string(std::strerror(errno)));
  }
  return socket_fd;
}

FileDescriptor make_udp_socket(const std::string& host, std::uint16_t port,
                               bool bind_socket) {
  FileDescriptor socket_fd(new int(socket(AF_INET, SOCK_DGRAM, 0)));
  if (*socket_fd < 0) {
    throw std::runtime_error(std::string("UDP socket failed: ") + std::strerror(errno));
  }
  const auto address = resolve_ipv4(host, port);
  if (bind_socket) {
    if (bind(*socket_fd, reinterpret_cast<const sockaddr*>(&address), sizeof(address)) != 0) {
      throw std::runtime_error("UDP bind failed: " + std::string(std::strerror(errno)));
    }
  } else if (connect(*socket_fd, reinterpret_cast<const sockaddr*>(&address),
                     sizeof(address)) != 0) {
    throw std::runtime_error("UDP connect failed: " + std::string(std::strerror(errno)));
  }
  return socket_fd;
}

std::string peer_uid_identity(int socket) {
  ucred credentials{};
  socklen_t size = sizeof(credentials);
  if (getsockopt(socket, SOL_SOCKET, SO_PEERCRED, &credentials, &size) != 0 ||
      size != sizeof(credentials)) {
    throw std::runtime_error("cannot read Unix Socket peer credentials");
  }
  return "uid:" + std::to_string(credentials.uid);
}

bool socket_write_all(int socket, const std::uint8_t* data, std::size_t size) {
  while (size > 0) {
    const auto written = send(socket, data, size, MSG_NOSIGNAL);
    if (written <= 0) {
      return false;
    }
    data += written;
    size -= static_cast<std::size_t>(written);
  }
  return true;
}

bool socket_read_exact(int socket, std::uint8_t* data, std::size_t size) {
  while (size > 0) {
    const auto received = recv(socket, data, size, 0);
    if (received <= 0) {
      return false;
    }
    data += received;
    size -= static_cast<std::size_t>(received);
  }
  return true;
}

SslPtr start_tls_client(SSL_CTX* context, int socket, const std::string& server_name) {
  SslPtr ssl(SSL_new(context));
  if (!ssl || SSL_set_fd(ssl.get(), socket) != 1 || SSL_set1_host(ssl.get(), server_name.c_str()) != 1) {
    throw std::runtime_error("TLS client setup failed: " + openssl_error());
  }
  if (SSL_connect(ssl.get()) != 1) {
    throw std::runtime_error("TLS client handshake failed: " + openssl_error());
  }
  return ssl;
}

SslPtr start_tls_server(SSL_CTX* context, int socket) {
  enable_socket_timeouts(socket);
  SslPtr ssl(SSL_new(context));
  if (!ssl || SSL_set_fd(ssl.get(), socket) != 1) {
    throw std::runtime_error("TLS server setup failed: " + openssl_error());
  }
  if (SSL_accept(ssl.get()) != 1) {
    throw std::runtime_error("TLS server handshake failed: " + openssl_error());
  }
  return ssl;
}

std::string peer_common_name(SSL* ssl) {
  std::unique_ptr<X509, decltype(&X509_free)> certificate(SSL_get1_peer_certificate(ssl),
                                                          X509_free);
  if (!certificate) {
    return {};
  }
  std::array<char, 128> identity{};
  const int length = X509_NAME_get_text_by_NID(X509_get_subject_name(certificate.get()),
                                               NID_commonName, identity.data(),
                                               static_cast<int>(identity.size()));
  if (length <= 0 || static_cast<std::size_t>(length) >= identity.size()) {
    return {};
  }
  return std::string(identity.data(), static_cast<std::size_t>(length));
}

bool ssl_write_all(SSL* ssl, const std::uint8_t* data, std::size_t size) {
  while (size > 0) {
    const int written = SSL_write(ssl, data, static_cast<int>(size));
    if (written <= 0) {
      return false;
    }
    data += written;
    size -= static_cast<std::size_t>(written);
  }
  return true;
}

bool ssl_read_exact(SSL* ssl, std::uint8_t* data, std::size_t size) {
  while (size > 0) {
    const int received = SSL_read(ssl, data, static_cast<int>(size));
    if (received <= 0) {
      return false;
    }
    data += received;
    size -= static_cast<std::size_t>(received);
  }
  return true;
}

std::string openssl_error() {
  const auto code = ERR_get_error();
  if (code == 0) {
    return "no OpenSSL error";
  }
  std::array<char, 256> message{};
  ERR_error_string_n(code, message.data(), message.size());
  return message.data();
}

}  // namespace s600
