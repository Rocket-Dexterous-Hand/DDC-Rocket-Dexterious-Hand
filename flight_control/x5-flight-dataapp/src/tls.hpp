#pragma once

#include <openssl/ssl.h>

#include <cstdint>
#include <memory>
#include <string>

namespace s600 {

struct SslContextDeleter {
  void operator()(SSL_CTX* context) const { SSL_CTX_free(context); }
};

struct SslDeleter {
  void operator()(SSL* ssl) const { SSL_free(ssl); }
};

struct FileDescriptorDeleter {
  void operator()(int* descriptor) const;
};

using SslContextPtr = std::unique_ptr<SSL_CTX, SslContextDeleter>;
using SslPtr = std::unique_ptr<SSL, SslDeleter>;
using FileDescriptor = std::unique_ptr<int, FileDescriptorDeleter>;

struct TlsFiles {
  std::string ca;
  std::string certificate;
  std::string key;
};

SslContextPtr make_client_context(const TlsFiles& files);
SslContextPtr make_server_context(const TlsFiles& files);
FileDescriptor connect_tcp(const std::string& host, std::uint16_t port);
FileDescriptor connect_unix(const std::string& path);
FileDescriptor make_tcp_listener(const std::string& host, std::uint16_t port);
FileDescriptor make_unix_listener(const std::string& path);
FileDescriptor make_udp_socket(const std::string& host, std::uint16_t port, bool bind_socket);
std::string peer_uid_identity(int socket);
bool socket_write_all(int socket, const std::uint8_t* data, std::size_t size);
bool socket_read_exact(int socket, std::uint8_t* data, std::size_t size);
SslPtr start_tls_client(SSL_CTX* context, int socket, const std::string& server_name);
SslPtr start_tls_server(SSL_CTX* context, int socket);
std::string peer_common_name(SSL* ssl);
bool ssl_write_all(SSL* ssl, const std::uint8_t* data, std::size_t size);
bool ssl_read_exact(SSL* ssl, std::uint8_t* data, std::size_t size);
std::string openssl_error();

}  // namespace s600
