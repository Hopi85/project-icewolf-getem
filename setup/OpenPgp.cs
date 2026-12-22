// =====================================================================
//  OpenPGP signature check for LibreWolf's downloads.
//
//  LibreWolf publishes a detached OpenPGP signature (.sig) for every package. It covers the WHOLE
//  package, including omni.ja (the browser's own program code) and librewolf.cfg, which carry no
//  Windows signature of their own.
//
//  Trust: only LibreWolf's PRIMARY key is pinned (by fingerprint). LibreWolf signs its packages with
//  subkeys that it replaces from time to time; a subkey is accepted only if the pinned primary key
//  has signed it, it may be used for signing, and it is neither revoked nor expired.
//
//  Used by IcewolfSetup.cs (updater) and by build.ps1 (Add-Type). Language level: C# 5, no packages.
//  Only what is needed here is supported: v4 keys, RSA and Ed25519, SHA-256/384/512, binary signatures.
//  Everything else is refused.
// =====================================================================
using System;
using System.Collections.Generic;
using System.IO;
using System.Numerics;
using System.Security.Cryptography;
using System.Text;

namespace Icewolf.Setup
{
    public static class OpenPgp
    {
        /// <summary>LibreWolf Maintainers (gpg@librewolf.net), primary key, in use since 2022.</summary>
        public const string LibreWolfPrimaryKey = "662E3CDD6FE329002D0CA5BB40339DD82B12EF16";

        public sealed class PgpException : Exception
        {
            public PgpException(string message) : base(message) { }
        }

        private sealed class Packet { public int Tag; public byte[] Body; }

        private sealed class Key
        {
            public byte[] Body;
            public string Fingerprint;
            public DateTime Created;
            public int Algorithm;
            public byte[] Modulus, Exponent;      // RSA
            public byte[] EdPoint;                // Ed25519
        }

        private sealed class Signature
        {
            public int Type, KeyAlgorithm, HashAlgorithm;
            public byte[] Trailer;                // the signed part of the signature packet itself
            public byte[] HashStart;
            public DateTime Created;
            public bool HasCreated;
            public long KeyLifetime;              // seconds, 0 = does not expire
            public long SignatureLifetime;
            public int KeyFlags = -1;
            public string IssuerFingerprint;
            public byte[] Rsa, EdSignature;
            public bool UnknownCritical;
        }

        private sealed class Subkey
        {
            public Key Key;
            public Signature Binding;             // newest valid one
            public bool Revoked;
        }

        // ---------------------------------------------------------- public entry point
        /// <summary>
        /// Checks a detached signature. armoredKeys: one or more copies of the publisher's public key
        /// (e.g. the built-in one and a fresh one); revocations found in any copy count.
        /// Returns the fingerprint of the signing key; throws PgpException if anything is not right.
        /// </summary>
        public static string VerifyDetached(string file, byte[] signature, string primaryFingerprint, string[] armoredKeys)
        {
            try { return Verify(file, signature, primaryFingerprint, armoredKeys); }
            catch (PgpException) { throw; }
            catch (IOException) { throw; }
            catch (Exception ex) { throw new PgpException("The signature could not be read (" + ex.GetType().Name + ")."); }
        }

        private static string Verify(string file, byte[] signature, string primaryFingerprint, string[] armoredKeys)
        {
            Signature sig = null;
            foreach (Packet p in ReadPackets(signature))
            {
                if (p.Tag != 2) throw new PgpException("The signature file has unexpected contents.");
                if (sig != null) throw new PgpException("The signature file contains more than one signature.");
                sig = ParseSignature(p.Body);
            }
            if (sig == null) throw new PgpException("The signature file is empty.");
            if (sig.Type != 0x00) throw new PgpException("Unexpected signature type.");
            if (sig.IssuerFingerprint == null || !sig.HasCreated) throw new PgpException("The signature does not name its key and date.");
            if (sig.UnknownCritical) throw new PgpException("The signature has requirements that are not supported.");

            DateTime now = DateTime.UtcNow;
            if (sig.Created > now.AddDays(1)) throw new PgpException("The signature is dated in the future - is this PC's clock right?");
            if (sig.SignatureLifetime != 0 && sig.Created.AddSeconds(sig.SignatureLifetime) < now) throw new PgpException("The signature has expired.");

            Key signer = FindSigningKey(sig.IssuerFingerprint, primaryFingerprint, armoredKeys, now);
            if (sig.Created < signer.Created.AddDays(-1)) throw new PgpException("The signature is older than its key.");

            byte[] hash;
            using (FileStream fs = File.OpenRead(file)) hash = HashWithTrailer(sig, fs);
            if (!CheckSignature(signer, sig, hash))
                throw new PgpException("The download does not match LibreWolf's signature.");
            return signer.Fingerprint;
        }

        // ---------------------------------------------------------- keys
        private static Key FindSigningKey(string issuer, string primaryFingerprint, string[] armoredKeys, DateTime now)
        {
            Key primary = null;
            var subkeys = new Dictionary<string, Subkey>(StringComparer.OrdinalIgnoreCase);

            foreach (string armored in armoredKeys)
            {
                if (string.IsNullOrEmpty(armored)) continue;
                Key block = null;                 // primary key of this copy
                Subkey current = null;
                bool inUserId = false;
                foreach (Packet p in ReadPackets(Dearmor(armored)))
                {
                    if (p.Tag == 6)
                    {
                        block = ParseKey(p.Body);
                        current = null; inUserId = false;
                        // A different key must never be used, whatever server it came from.
                        if (block == null || !string.Equals(block.Fingerprint, primaryFingerprint, StringComparison.OrdinalIgnoreCase))
                            throw new PgpException("The public key is not LibreWolf's.");
                        primary = block;
                    }
                    else if (block == null) continue;
                    else if (p.Tag == 13 || p.Tag == 17) { current = null; inUserId = true; }
                    else if (p.Tag == 14)
                    {
                        inUserId = false; current = null;
                        Key k = ParseKey(p.Body);
                        if (k == null) continue;                              // algorithm not supported
                        if (!subkeys.TryGetValue(k.Fingerprint, out current))
                        {
                            current = new Subkey { Key = k };
                            subkeys[k.Fingerprint] = current;
                        }
                    }
                    else if (p.Tag == 2)
                    {
                        Signature s;
                        try { s = ParseSignature(p.Body); } catch (PgpException) { continue; }
                        if (s.Type == 0x20 && !inUserId && current == null)
                        {
                            if (CheckSignature(block, s, HashKeys(s, block, null))) throw new PgpException("LibreWolf has revoked its key.");
                        }
                        else if (current != null && (s.Type == 0x18 || s.Type == 0x28))
                        {
                            if (!CheckSignature(block, s, HashKeys(s, block, current.Key))) continue;
                            if (s.Type == 0x28) current.Revoked = true;
                            else if (s.HasCreated && !s.UnknownCritical && (current.Binding == null || s.Created > current.Binding.Created)) current.Binding = s;
                        }
                    }
                }
            }
            if (primary == null) throw new PgpException("LibreWolf's public key is missing.");

            Subkey sub;
            if (!subkeys.TryGetValue(issuer, out sub) || sub.Binding == null)
                throw new PgpException("The download is signed with a key that does not belong to LibreWolf (" + issuer + ").");
            if (sub.Revoked) throw new PgpException("The download is signed with a key that LibreWolf has revoked (" + issuer + ").");
            if (sub.Binding.KeyFlags < 0 || (sub.Binding.KeyFlags & 0x02) == 0) throw new PgpException("The key is not meant for signing.");
            if (sub.Binding.KeyLifetime != 0 && sub.Key.Created.AddSeconds(sub.Binding.KeyLifetime) < now)
                throw new PgpException("LibreWolf's signing key has expired (" + issuer + ").");
            return sub.Key;
        }

        private static Key ParseKey(byte[] b)
        {
            if (b.Length < 6 || b[0] != 4) return null;
            var k = new Key { Body = b, Created = Time(b, 1), Algorithm = b[5] };
            int pos = 6;
            if (k.Algorithm == 1 || k.Algorithm == 3)
            {
                k.Modulus = ReadMpi(b, ref pos);
                k.Exponent = ReadMpi(b, ref pos);
                if (k.Modulus.Length < 256) return null;                      // under 2048 bits: too weak
            }
            else if (k.Algorithm == 22)                                       // Ed25519, original form
            {
                byte[] oid = { 0x2B, 0x06, 0x01, 0x04, 0x01, 0xDA, 0x47, 0x0F, 0x01 };
                if (b[pos++] != oid.Length) return null;
                foreach (byte o in oid) if (b[pos++] != o) return null;
                byte[] point = ReadMpi(b, ref pos);
                if (point.Length != 33 || point[0] != 0x40) return null;
                k.EdPoint = Slice(point, 1, 32);
            }
            else if (k.Algorithm == 27) k.EdPoint = Slice(b, pos, 32);        // Ed25519, RFC 9580 form
            else return null;

            using (var sha = SHA1.Create())
                k.Fingerprint = BitConverter.ToString(sha.ComputeHash(Join(new byte[] { 0x99, (byte)(b.Length >> 8), (byte)b.Length }, b))).Replace("-", "");
            return k;
        }

        // ---------------------------------------------------------- signatures
        private static Signature ParseSignature(byte[] b)
        {
            if (b.Length < 10 || b[0] != 4) throw new PgpException("Unsupported signature version.");
            var s = new Signature { Type = b[1], KeyAlgorithm = b[2], HashAlgorithm = b[3] };
            int hashedLen = (b[4] << 8) | b[5];
            int end = 6 + hashedLen;
            // Only the hashed (= signed) part is used; the unhashed part could be changed by anyone.
            ReadSubpackets(Slice(b, 6, hashedLen), s);
            s.Trailer = Join(Slice(b, 0, end), new byte[] { 4, 0xFF, (byte)(end >> 24), (byte)(end >> 16), (byte)(end >> 8), (byte)end });
            int pos = end + 2 + ((b[end] << 8) | b[end + 1]);
            s.HashStart = Slice(b, pos, 2);
            pos += 2;
            if (s.KeyAlgorithm == 1 || s.KeyAlgorithm == 3) s.Rsa = ReadMpi(b, ref pos);
            else if (s.KeyAlgorithm == 22) s.EdSignature = Join(PadLeft(ReadMpi(b, ref pos), 32), PadLeft(ReadMpi(b, ref pos), 32));
            else if (s.KeyAlgorithm == 27) s.EdSignature = Slice(b, pos, 64);
            else throw new PgpException("Unsupported signature algorithm.");
            return s;
        }

        private static void ReadSubpackets(byte[] d, Signature s)
        {
            int pos = 0;
            while (pos < d.Length)
            {
                int len = d[pos++];
                if (len == 255) { len = (d[pos] << 24) | (d[pos + 1] << 16) | (d[pos + 2] << 8) | d[pos + 3]; pos += 4; }
                else if (len >= 192) len = ((len - 192) << 8) + d[pos++] + 192;
                if (len < 1) throw new PgpException("Damaged signature.");
                byte[] v = Slice(d, pos, len);
                pos += len;
                switch (v[0] & 0x7F)
                {
                    case 2: s.Created = Time(v, 1); s.HasCreated = true; break;
                    case 3: s.SignatureLifetime = Number(v, 1); break;
                    case 9: s.KeyLifetime = Number(v, 1); break;
                    case 27: s.KeyFlags = v.Length > 1 ? v[1] : 0; break;
                    case 33:
                        if (v.Length == 22 && v[1] == 4) s.IssuerFingerprint = BitConverter.ToString(v, 2, 20).Replace("-", "");
                        break;
                    case 7: case 11: case 16: case 21: case 22: case 23: case 25: case 29: case 30: case 32: break;   // known, not needed
                    default: if ((v[0] & 0x80) != 0) s.UnknownCritical = true; break;
                }
            }
        }

        private static HashAlgorithm NewHash(int id)
        {
            switch (id)
            {
                case 8: return SHA256.Create();
                case 9: return SHA384.Create();
                case 10: return SHA512.Create();
                default: throw new PgpException("Unsupported or outdated hash algorithm.");
            }
        }

        private static byte[] HashWithTrailer(Signature s, Stream data)
        {
            using (HashAlgorithm h = NewHash(s.HashAlgorithm))
            {
                var buffer = new byte[1 << 20];
                int n;
                while ((n = data.Read(buffer, 0, buffer.Length)) > 0) h.TransformBlock(buffer, 0, n, null, 0);
                h.TransformFinalBlock(s.Trailer, 0, s.Trailer.Length);
                return h.Hash;
            }
        }

        private static byte[] HashKeys(Signature s, Key primary, Key subkey)
        {
            using (var ms = new MemoryStream())
            {
                foreach (Key k in new Key[] { primary, subkey })
                {
                    if (k == null) continue;
                    ms.WriteByte(0x99); ms.WriteByte((byte)(k.Body.Length >> 8)); ms.WriteByte((byte)k.Body.Length);
                    ms.Write(k.Body, 0, k.Body.Length);
                }
                ms.Position = 0;
                try { return HashWithTrailer(s, ms); }
                catch (PgpException) { return null; }          // e.g. an old SHA-1 signature: does not count
            }
        }

        private static bool CheckSignature(Key key, Signature s, byte[] hash)
        {
            if (hash == null || hash[0] != s.HashStart[0] || hash[1] != s.HashStart[1]) return false;
            if (s.Rsa != null && key.Modulus != null)
            {
                string oid = s.HashAlgorithm == 8 ? "2.16.840.1.101.3.4.2.1" : s.HashAlgorithm == 9 ? "2.16.840.1.101.3.4.2.2" : "2.16.840.1.101.3.4.2.3";
                using (var rsa = new RSACryptoServiceProvider())
                {
                    rsa.PersistKeyInCsp = false;
                    rsa.ImportParameters(new RSAParameters { Modulus = key.Modulus, Exponent = key.Exponent });
                    if (s.Rsa.Length > key.Modulus.Length) return false;
                    return rsa.VerifyHash(hash, oid, PadLeft(s.Rsa, key.Modulus.Length));
                }
            }
            if (s.EdSignature != null && key.EdPoint != null) return Ed25519.Verify(key.EdPoint, hash, s.EdSignature);
            return false;
        }

        // ---------------------------------------------------------- packet reading
        private static List<Packet> ReadPackets(byte[] d)
        {
            var list = new List<Packet>();
            int pos = 0;
            while (pos < d.Length)
            {
                int head = d[pos++];
                if ((head & 0x80) == 0) throw new PgpException("Damaged OpenPGP data.");
                int tag, len;
                if ((head & 0x40) != 0)
                {
                    tag = head & 0x3F;
                    len = d[pos++];
                    if (len == 255) { len = (d[pos] << 24) | (d[pos + 1] << 16) | (d[pos + 2] << 8) | d[pos + 3]; pos += 4; }
                    else if (len >= 224) throw new PgpException("Unsupported OpenPGP data.");
                    else if (len >= 192) len = ((len - 192) << 8) + d[pos++] + 192;
                }
                else
                {
                    tag = (head >> 2) & 0x0F;
                    int kind = head & 3;
                    if (kind == 3) throw new PgpException("Unsupported OpenPGP data.");
                    len = 0;
                    for (int i = 0; i < (1 << kind); i++) len = (len << 8) | d[pos++];
                }
                list.Add(new Packet { Tag = tag, Body = Slice(d, pos, len) });
                pos += len;
            }
            return list;
        }

        /// <summary>Text form (BEGIN PGP ...) to bytes. The checksum line is not needed: the contents are verified.</summary>
        private static byte[] Dearmor(string text)
        {
            var sb = new StringBuilder();
            bool inside = false, body = false;
            foreach (string raw in text.Replace("\r", "").Split('\n'))
            {
                string line = raw.Trim();
                if (line.StartsWith("-----BEGIN PGP PUBLIC KEY BLOCK", StringComparison.Ordinal)) { inside = true; body = false; continue; }
                if (!inside) continue;
                if (line.StartsWith("-----END", StringComparison.Ordinal)) break;
                if (!body) { if (line.Length == 0) body = true; continue; }
                if (line.StartsWith("=", StringComparison.Ordinal)) continue;
                sb.Append(line);
            }
            if (sb.Length == 0) throw new PgpException("The public key could not be read.");
            return Convert.FromBase64String(sb.ToString());
        }

        private static byte[] ReadMpi(byte[] d, ref int pos)
        {
            int bytes = (((d[pos] << 8) | d[pos + 1]) + 7) / 8;
            byte[] r = Slice(d, pos + 2, bytes);
            pos += 2 + bytes;
            return r;
        }

        private static long Number(byte[] d, int pos)
        {
            return ((long)d[pos] << 24) | ((long)d[pos + 1] << 16) | ((long)d[pos + 2] << 8) | d[pos + 3];
        }

        private static DateTime Time(byte[] d, int pos)
        {
            return new DateTime(1970, 1, 1, 0, 0, 0, DateTimeKind.Utc).AddSeconds(Number(d, pos));
        }

        private static byte[] Slice(byte[] d, int pos, int len)
        {
            if (len < 0 || pos < 0 || len > d.Length - pos) throw new PgpException("Damaged OpenPGP data.");
            var r = new byte[len];
            Buffer.BlockCopy(d, pos, r, 0, len);
            return r;
        }

        private static byte[] PadLeft(byte[] d, int len)
        {
            if (d.Length > len) throw new PgpException("Damaged signature.");
            var r = new byte[len];
            Buffer.BlockCopy(d, 0, r, len - d.Length, d.Length);
            return r;
        }

        internal static byte[] Join(params byte[][] parts)
        {
            using (var ms = new MemoryStream())
            {
                foreach (byte[] p in parts) ms.Write(p, 0, p.Length);
                return ms.ToArray();
            }
        }
    }

    /// <summary>
    /// Ed25519 signature check (RFC 8032). Windows' .NET Framework has none built in. It only ever handles
    /// public data, so it does not need to run in constant time.
    /// </summary>
    internal static class Ed25519
    {
        private static readonly BigInteger P = BigInteger.Pow(2, 255) - 19;
        private static readonly BigInteger L = BigInteger.Pow(2, 252) + BigInteger.Parse("27742317777372353535851937790883648493");
        private static readonly BigInteger D = Mod(-121665 * Inverse(121666));
        private static readonly BigInteger SqrtM1 = BigInteger.ModPow(2, (P - 1) / 4, P);
        private static readonly BigInteger[] Base = MakeBase();

        public static bool Verify(byte[] publicKey, byte[] message, byte[] signature)
        {
            if (publicKey.Length != 32 || signature.Length != 64) return false;
            var r = new byte[32]; var sBytes = new byte[32];
            Buffer.BlockCopy(signature, 0, r, 0, 32);
            Buffer.BlockCopy(signature, 32, sBytes, 0, 32);
            BigInteger s = FromBytes(sBytes);
            if (s >= L) return false;
            BigInteger[] a = Decode(publicKey), rp = Decode(r);
            if (a == null || rp == null) return false;
            BigInteger h;
            using (var sha = SHA512.Create()) h = FromBytes(sha.ComputeHash(OpenPgp.Join(r, publicKey, message))) % L;
            return Same(Multiply(Base, s), Add(rp, Multiply(a, h)));
        }

        private static BigInteger FromBytes(byte[] little)
        {
            var b = new byte[little.Length + 1];              // extra zero byte: always positive
            Buffer.BlockCopy(little, 0, b, 0, little.Length);
            return new BigInteger(b);
        }

        private static BigInteger Mod(BigInteger v) { v %= P; return v.Sign < 0 ? v + P : v; }
        private static BigInteger Inverse(BigInteger v) { return BigInteger.ModPow(Mod(v), P - 2, P); }

        private static BigInteger[] MakeBase()
        {
            BigInteger y = Mod(4 * Inverse(5));
            BigInteger x = RecoverX(y, false).Value;
            return new BigInteger[] { x, y, BigInteger.One, Mod(x * y) };
        }

        private static BigInteger? RecoverX(BigInteger y, bool odd)
        {
            if (y >= P) return null;
            BigInteger x2 = Mod((y * y - 1) * Inverse(D * y * y + 1));
            if (x2.IsZero) return odd ? (BigInteger?)null : BigInteger.Zero;
            BigInteger x = BigInteger.ModPow(x2, (P + 3) / 8, P);
            if (Mod(x * x - x2) != 0) x = Mod(x * SqrtM1);
            if (Mod(x * x - x2) != 0) return null;
            if (x.IsEven == odd) x = P - x;
            return x;
        }

        private static BigInteger[] Decode(byte[] encoded)
        {
            var b = (byte[])encoded.Clone();
            bool odd = (b[31] & 0x80) != 0;
            b[31] &= 0x7F;
            BigInteger y = FromBytes(b);
            BigInteger? x = RecoverX(y, odd);
            if (x == null) return null;
            return new BigInteger[] { x.Value, y, BigInteger.One, Mod(x.Value * y) };
        }

        private static BigInteger[] Add(BigInteger[] p, BigInteger[] q)
        {
            BigInteger a = Mod((p[1] - p[0]) * (q[1] - q[0])), b = Mod((p[1] + p[0]) * (q[1] + q[0]));
            BigInteger c = Mod(2 * p[3] * q[3] * D), d = Mod(2 * p[2] * q[2]);
            BigInteger e = b - a, f = d - c, g = d + c, h = b + a;
            return new BigInteger[] { Mod(e * f), Mod(g * h), Mod(f * g), Mod(e * h) };
        }

        private static BigInteger[] Multiply(BigInteger[] p, BigInteger n)
        {
            BigInteger[] r = { BigInteger.Zero, BigInteger.One, BigInteger.One, BigInteger.Zero };
            while (n > 0)
            {
                if (!n.IsEven) r = Add(r, p);
                p = Add(p, p);
                n >>= 1;
            }
            return r;
        }

        private static bool Same(BigInteger[] p, BigInteger[] q)
        {
            return Mod(p[0] * q[2] - q[0] * p[2]).IsZero && Mod(p[1] * q[2] - q[1] * p[2]).IsZero;
        }
    }
}
