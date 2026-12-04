using System;
using System.IO;
using System.Security.Cryptography;

namespace PikesPeak
{
    public static class Sha256File
    {
        public static string Of(string path)
        {
            using (FileStream fs = new FileStream(path, FileMode.Open, FileAccess.Read, FileShare.Read))
            using (SHA256 h = SHA256.Create())
            {
                return Hex(h.ComputeHash(fs));
            }
        }

        public static string Hex(byte[] hash)
        {
            return BitConverter.ToString(hash).Replace("-", "");
        }
    }
}
