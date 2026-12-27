package com.example.digitalselection.offline

import android.app.ActivityManager
import android.content.Context
import android.net.Uri
import java.io.File
import java.security.MessageDigest
import java.util.concurrent.atomic.AtomicBoolean
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.withContext

object PhoneNative {
    init{System.loadLibrary("phone_ai")}
    external fun load(path:String):String
    external fun generate(prompt:String,grammar:String,maxTokens:Int,timeoutMs:Long):String
    external fun cancel()
    external fun reset()
    external fun unload()
}

data class PhoneModelStatus(val present:Boolean,val name:String?,val bytes:Long,val verified:Boolean)

class PhoneModel(private val context:Context) {
    private val dir=File(context.filesDir,"phone-model").apply{mkdirs()}
    val modelFile get()=File(dir,"model.gguf")
    internal fun readSuite(name: String): GapSuite =
        context.assets.open(name).use { GapSuite.parse(name, it.readBytes()) }
    internal val reportStore = GapReportStore(context.noBackupFilesDir)
    private val meta get()=File(dir,"model.json")
    private val gson=com.google.gson.Gson()
    private val stopped=AtomicBoolean(false)
    @Volatile var loaded=false;private set
    fun status():PhoneModelStatus=runCatching {
        val m=com.google.gson.JsonParser.parseString(meta.readText()).asJsonObject
        PhoneModelStatus(modelFile.isFile,m.get("name").asString,modelFile.length(),modelFile.length()==m.get("bytes").asLong)
    }.getOrDefault(PhoneModelStatus(false,null,0,false))
    // Official Qwen GGUF hashes are supplied by a small versioned catalog, not
    // inferred from a user-controlled filename. Integrity is checked on import.
    private fun catalog():Map<String,String> = context.assets.open("phone-models.json").bufferedReader().use{
        com.google.gson.JsonParser.parseReader(it).asJsonArray.associate{v->v.asJsonObject.let{m->m.get("sha256").asString to m.get("name").asString}}
    }
    suspend fun import(uri:Uri)=withContext(Dispatchers.IO) {
        check(!loaded){"请先卸载内存中的模型，再更换文件"};stopped.set(false)
        val temp=File(dir,"model.pending");val digest=MessageDigest.getInstance("SHA-256");var size=0L
        try {
            context.contentResolver.openInputStream(uri)!!.use{input->temp.outputStream().use{output->
                val buffer=ByteArray(1024*1024)
                while(true){check(!stopped.get()){"已取消导入"};val n=input.read(buffer);if(n<0)break;size+=n;require(size<=3_000_000_000L){"模型文件过大"};digest.update(buffer,0,n);output.write(buffer,0,n)}
            }}
            val magic=ByteArray(4);require(temp.inputStream().use{it.read(magic)}==4 && magic.contentEquals(byteArrayOf(71,71,85,70))){"不是GGUF模型"}
            val hash=digest.digest().joinToString(""){"%02x".format(it)};val name=catalog()[hash] ?: error("模型校验未通过：请使用支持清单中的官方量化权重")
            check(temp.renameTo(modelFile)){"模型保存失败"};meta.writeText(gson.toJson(mapOf("name" to name,"bytes" to size,"sha256" to hash)))
            status()
        } finally{temp.delete()}
    }
    suspend fun load()=withContext(Dispatchers.IO) {
        val s=status();check(s.present && s.verified){"请先导入并校验模型"}
        val info=ActivityManager.MemoryInfo();(context.getSystemService(Context.ACTIVITY_SERVICE) as ActivityManager).getMemoryInfo(info)
        check(info.availMem>s.bytes+650_000_000L){"可用内存不足，请关闭占用较多的应用或改用较小模型"}
        val message=PhoneNative.load(modelFile.absolutePath);check(message=="ok"){message};loaded=true;stopped.set(false)
    }
    suspend fun generate(prompt:String,grammar:String,remainingMs:Long=60_000):String=withContext(Dispatchers.IO){check(loaded);PhoneNative.generate(prompt,grammar,128,remainingMs.coerceIn(1,60_000))}
    fun begin(){stopped.set(false);if(loaded)PhoneNative.reset()}
    fun cancel(){stopped.set(true);if(loaded)PhoneNative.cancel()}
    suspend fun unload()=withContext(Dispatchers.IO){if(loaded){PhoneNative.cancel();PhoneNative.unload()};loaded=false}
    suspend fun delete()=withContext(Dispatchers.IO){unload();modelFile.delete();meta.delete();Unit}
}
